import json
import os
import subprocess
import sys
from importlib import metadata

import pytest
from find import ask
from subactor_search import autoupdate
from subactor_search.indexer import index_fleet


def test_find_cli_returns_the_same_evidence_as_the_library(tmp_path):
    root = tmp_path / "fleet"
    repo = root / "example" / "meter"
    repo.mkdir(parents=True)
    (repo / "README.md").write_text("Measure the latency of jobs.\n", encoding="utf-8")
    db = tmp_path / "state" / "index.sqlite"
    index_fleet(db, root)
    query = "project:example/meter text:latency"
    result = subprocess.run(
        [sys.executable, "-m", "find", "--db", str(db), "ask", query, "--json"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "NO_AUTOUPDATE": "1"},
    )
    answer = json.loads(result.stdout)
    assert answer["status"] == "ok"
    assert answer["evidence"][0]["project"] == "example/meter"
    assert answer["evidence"] == ask(db, query)["evidence"]


@pytest.mark.parametrize(("module", "command"), [
    ("find", "python -m find"),
    ("subactor_search", "subactor-search"),
])
def test_subcommand_help_names_the_invocation(module, command):
    result = subprocess.run(
        [sys.executable, "-m", module, "ask", "--help"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "NO_AUTOUPDATE": "1"},
    )
    assert result.stdout.startswith(f"usage: {command} ask ")


@pytest.mark.parametrize(("entry_points", "expected"), [
    (None, "subactor-search"),
    ("[console_scripts]\ndune = dune.__main__:main", "subactor-search"),
    ("[console_scripts]\nsubactor-search = subactor_search.__main__:main", "find"),
])
def test_update_check_uses_the_installed_search_distribution(tmp_path, monkeypatch, entry_points, expected):
    def distribution(name):
        if name != "find" or entry_points is None:
            raise metadata.PackageNotFoundError(name)
        return metadata.PathDistribution(tmp_path)

    if entry_points is not None:
        (tmp_path / "entry_points.txt").write_text(entry_points, encoding="utf-8")
    monkeypatch.setattr(metadata, "distribution", distribution)
    monkeypatch.setattr(metadata, "version", lambda name: "1.0")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("NO_AUTOUPDATE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    checks = []
    monkeypatch.setattr(autoupdate, "_spawn_detached_check", lambda *args: checks.append(args))
    autoupdate.check_for_updates()
    assert checks == [(expected, "1.0", tmp_path / expected / "update_check.json")]


def test_reads_use_service_index_without_redirecting_writes(tmp_path, monkeypatch):
    from subactor_search.storage import default_db
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cache = tmp_path / ".cache/subactor-search/index.sqlite"
    service = tmp_path / "state/subactor-search/index.sqlite"
    assert default_db() == cache
    service.parent.mkdir(parents=True)
    service.touch()
    assert default_db() == service
    assert default_db(write=True) == cache
    cache.parent.mkdir(parents=True)
    cache.touch()
    assert default_db() == cache
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "isolated"))
    assert default_db() == tmp_path / "isolated/subactor-search/index.sqlite"


def test_find_implicit_read_and_explicit_database(tmp_path, monkeypatch):
    from subactor_search.__main__ import main
    from subactor_search import __main__ as cli
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NO_AUTOUPDATE", "1")
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    service = tmp_path / ".local/state/subactor-search/index.sqlite"
    service.parent.mkdir(parents=True)
    service.touch()
    paths = []
    monkeypatch.setattr(cli, "status", lambda db: paths.append(db) or {})
    main(["status"])
    main(["--db", str(tmp_path / "other.sqlite"), "status"])
    assert paths == [service, tmp_path / "other.sqlite"]
    monkeypatch.setattr(cli, "index_fleet", lambda db, *a, **k: paths.append(db) or {"failed": []})
    monkeypatch.setattr(cli, "index_intents", lambda db, *a, **k: paths.append(db) or {"failed": []})
    main(["index", "--skip-intents"])
    main(["index-intents"])
    assert paths[2:] == [tmp_path / ".cache/subactor-search/index.sqlite"] * 2


def test_cli_version_uses_search_metadata(monkeypatch):
    from subactor_search import __main__ as cli
    monkeypatch.setattr(autoupdate, "_search_distribution_name", lambda: "find")
    monkeypatch.setattr(cli, "_pkg_version", {"find": "1.0.0", "subactor-search": "0.1.0"}.__getitem__)
    assert cli._resolve_version() == "1.0.0"
