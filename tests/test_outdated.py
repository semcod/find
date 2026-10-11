"""Tests for fleet-wide outdated dependency scanner."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from subactor_search.mcp_server import handle_message
from subactor_search.outdated import (
    DeclaredDependency,
    VersionCache,
    compare_versions,
    extract_base_version,
    format_outdated_console,
    format_outdated_toon,
    parse_cargo_toml,
    parse_package_json,
    parse_pyproject_toml,
    parse_requirements_txt,
    parse_semver_tuple,
    resolve_package_version,
    scan_outdated_dependencies,
)


def test_parse_semver_tuple():
    assert parse_semver_tuple("1.2.3") == (1, 2, 3)
    assert parse_semver_tuple("v2.0") == (2, 0)
    assert parse_semver_tuple("0.4.6b1") == (0, 4, 6)
    assert parse_semver_tuple("invalid") == (0,)


def test_compare_versions():
    # Equal or older
    assert compare_versions("1.0.0", "1.0.0") == (False, "none")
    assert compare_versions("2.0.0", "1.9.9") == (False, "none")

    # Major bumps
    assert compare_versions("1.2.3", "2.0.0") == (True, "major")
    assert compare_versions("0.4.6", "1.0.0") == (True, "major")

    # Minor bumps
    assert compare_versions("1.2.3", "1.3.0") == (True, "minor")
    assert compare_versions("0.4.6", "0.5.0") == (True, "minor")

    # Patch bumps
    assert compare_versions("1.2.3", "1.2.4") == (True, "patch")
    assert compare_versions("0.4.6", "0.4.7") == (True, "patch")


def test_extract_base_version():
    assert extract_base_version("==1.2.3") == "1.2.3"
    assert extract_base_version(">=2.0.0, <3.0") == "2.0.0"
    assert extract_base_version("^18.2.0") == "18.2.0"
    assert extract_base_version("~1.0.4") == "1.0.4"
    assert extract_base_version("~=0.14.0") == "0.14.0"
    assert extract_base_version("==0.4.6 --hash=sha256:12345") == "0.4.6"
    assert extract_base_version(">=3.10 ; python_version<'3.12'") == "3.10"
    assert extract_base_version("") is None


def test_parse_pyproject_toml(tmp_path: Path):
    content = """
    [project]
    name = "demo"
    version = "0.1.0"
    dependencies = [
        "requests>=2.28.0",
        "urllib3<2,>=1.26.0",
        "fastapi==0.100.0",
    ]

    [project.optional-dependencies]
    test = [
        "pytest>=8.0.0",
    ]

    [tool.poetry.dependencies]
    python = "^3.11"
    pendulum = "^2.1.2"
    """
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(content, encoding="utf-8")

    deps = parse_pyproject_toml(pyproject)
    names = {d.name: d for d in deps}

    assert "requests" in names
    assert names["requests"].base_version == "2.28.0"
    assert names["requests"].ecosystem == "pypi"

    assert "fastapi" in names
    assert names["fastapi"].base_version == "0.100.0"

    assert "pytest" in names
    assert names["pytest"].base_version == "8.0.0"

    assert "pendulum" in names
    assert names["pendulum"].base_version == "2.1.2"
    # python itself should be skipped in poetry deps
    assert "python" not in names


def test_parse_requirements_txt(tmp_path: Path):
    content = """
    # Comments should be ignored
    pytest>=8.0.0
    black==24.3.0 --hash=sha256:abcd
    ruff
    -r other.txt
    -e .
    """
    req_file = tmp_path / "requirements.txt"
    req_file.write_text(content, encoding="utf-8")

    deps = parse_requirements_txt(req_file)
    names = {d.name: d for d in deps}

    assert "pytest" in names
    assert names["pytest"].base_version == "8.0.0"

    assert "black" in names
    assert names["black"].base_version == "24.3.0"

    assert "ruff" in names
    assert names["ruff"].base_version is None


def test_parse_package_json(tmp_path: Path):
    content = {
        "name": "my-app",
        "dependencies": {
            "react": "^18.2.0",
            "local-pkg": "workspace:*",
            "linked-pkg": "file:../linked",
        },
        "devDependencies": {
            "typescript": "~5.3.3",
            "@types/react": "^18.2.0",
        },
    }
    pkg_file = tmp_path / "package.json"
    pkg_file.write_text(json.dumps(content), encoding="utf-8")

    deps = parse_package_json(pkg_file)
    names = {d.name: d for d in deps}

    assert "react" in names
    assert names["react"].base_version == "18.2.0"
    assert names["react"].ecosystem == "npm"

    assert "typescript" in names
    assert names["typescript"].base_version == "5.3.3"

    assert "@types/react" in names
    assert names["@types/react"].base_version == "18.2.0"

    # Ignored protocols
    assert "local-pkg" not in names
    assert "linked-pkg" not in names


def test_parse_cargo_toml(tmp_path: Path):
    content = """
    [package]
    name = "crate-demo"
    version = "0.1.0"

    [dependencies]
    serde = "1.0.190"
    tokio = { version = "1.35.0", features = ["full"] }
    local-dep = { path = "../local" }

    [dev-dependencies]
    criterion = "0.5.1"

    [workspace.dependencies]
    anyhow = "1.0.80"
    """
    cargo_file = tmp_path / "Cargo.toml"
    cargo_file.write_text(content, encoding="utf-8")

    deps = parse_cargo_toml(cargo_file)
    names = {d.name: d for d in deps}

    assert "serde" in names
    assert names["serde"].base_version == "1.0.190"
    assert names["serde"].ecosystem == "cargo"

    assert "tokio" in names
    assert names["tokio"].base_version == "1.35.0"

    assert "criterion" in names
    assert names["criterion"].base_version == "0.5.1"

    assert "anyhow" in names
    assert names["anyhow"].base_version == "1.0.80"

    # Path dependency without version ignored
    assert "local-dep" not in names


def test_version_cache(tmp_path: Path):
    cache_file = tmp_path / "test_cache.json"
    cache = VersionCache(cache_file, ttl=100)

    assert cache.get("pypi:requests") is None
    cache.set("pypi:requests", "2.32.3")
    assert cache.get("pypi:requests") == "2.32.3"
    cache.save()

    # Re-read from disk
    cache2 = VersionCache(cache_file, ttl=100)
    assert cache2.get("pypi:requests") == "2.32.3"

    # Expired entry respects get_any for offline
    expired_cache = VersionCache(cache_file, ttl=-1)
    assert expired_cache.get("pypi:requests") is None
    assert expired_cache.get_any("pypi:requests") == "2.32.3"


def test_resolve_package_version_offline(tmp_path: Path):
    cache_file = tmp_path / "cache.json"
    cache = VersionCache(cache_file, ttl=3600)
    cache.set("pypi:flask", "3.0.0")
    cache.save()

    # When offline=True, it should retrieve from cache without network
    val = resolve_package_version("pypi", "flask", cache, offline=True)
    assert val == "3.0.0"

    val_unknown = resolve_package_version("pypi", "unknown_pkg", cache, offline=True)
    assert val_unknown is None


def test_scan_outdated_dependencies_mocked(tmp_path: Path):
    # Set up mock fleet directory
    fleet = tmp_path / "github"
    proj_a = fleet / "org1" / "proj_py"
    proj_a.mkdir(parents=True)
    (proj_a / ".git").mkdir()
    (proj_a / "pyproject.toml").write_text("""
    [project]
    name = "proj_py"
    dependencies = ["requests>=2.25.0", "fastapi==0.100.0"]
    """, encoding="utf-8")

    proj_b = fleet / "org1" / "proj_node"
    proj_b.mkdir(parents=True)
    (proj_b / ".git").mkdir()
    (proj_b / "package.json").write_text(json.dumps({
        "name": "proj_node",
        "dependencies": {"react": "^17.0.0"}
    }), encoding="utf-8")

    proj_c = fleet / "org2" / "proj_rust"
    proj_c.mkdir(parents=True)
    (proj_c / ".git").mkdir()
    (proj_c / "Cargo.toml").write_text("""
    [dependencies]
    serde = "1.0.100"
    """, encoding="utf-8")

    # Mock resolver by priming cache
    cache_file = tmp_path / "test_cache.json"
    cache = VersionCache(cache_file, ttl=86400)
    cache.set("pypi:requests", "2.32.0")  # minor bump: 2.25 -> 2.32
    cache.set("pypi:fastapi", "1.0.0")   # major bump: 0.100 -> 1.0.0
    cache.set("npm:react", "18.2.0")     # major bump: 17.0 -> 18.2
    cache.set("cargo:serde", "1.0.105")  # patch bump: 1.0.100 -> 1.0.105
    cache.save()

    with patch("subactor_search.outdated.get_cache_file", return_value=cache_file):
        report = scan_outdated_dependencies(
            root=fleet,
            project_pattern="*",
            offline=True,
        )

        assert report["schema"] == "subactor.search/outdated/v1"
        assert report["summary"]["projects_scanned"] == 3
        assert report["summary"]["projects_with_outdated"] == 3
        assert report["summary"]["outdated_dependencies_total"] == 4
        assert report["summary"]["by_bump_type"]["major"] == 2
        assert report["summary"]["by_bump_type"]["minor"] == 1
        assert report["summary"]["by_bump_type"]["patch"] == 1

        # Test filtering by ecosystem
        report_pypi = scan_outdated_dependencies(
            root=fleet,
            project_pattern="*",
            ecosystem="pypi",
            offline=True,
        )
        assert report_pypi["summary"]["projects_with_outdated"] == 1
        assert report_pypi["summary"]["by_ecosystem"]["pypi"] == 2
        assert report_pypi["summary"]["by_ecosystem"]["npm"] == 0

        # Test filtering by bump type
        report_patch = scan_outdated_dependencies(
            root=fleet,
            project_pattern="*",
            bump_type_filter="patch",
            offline=True,
        )
        assert report_patch["summary"]["outdated_dependencies_total"] == 1
        assert report_patch["results"][0]["packages"][0]["name"] == "serde"

        # Test formatters
        console_out = format_outdated_console(report)
        assert "Raport przestarzałych bibliotek" in console_out
        assert "requests" in console_out
        assert "react" in console_out

        toon_out = format_outdated_toon(report)
        assert "OUTDATED:" in toon_out
        assert "PKG: requests" in toon_out


def test_mcp_check_outdated_tool(tmp_path: Path):
    db_file = tmp_path / "test.sqlite"
    # Initialize empty db
    from subactor_search.storage import connect
    db = connect(db_file, write=True)
    db.close()

    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "check_outdated_dependencies",
            "arguments": {
                "project": "nonexistent/*",
                "format": "json",
                "offline": True,
            },
        },
    }
    response = handle_message(request, db_file)
    assert response is not None
    assert "result" in response
    payload = response["result"]["structuredContent"]
    assert payload["schema"] == "subactor.search/outdated/v1"
    assert payload["summary"]["outdated_dependencies_total"] == 0
