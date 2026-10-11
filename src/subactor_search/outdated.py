"""Fleet-wide outdated dependency scanner across Python, Node.js, and Rust ecosystems.

Extracts declared dependencies from manifests (pyproject.toml, requirements.txt, package.json,
Cargo.toml), queries upstream registries (PyPI, npm, crates.io) with persistent TTL caching,
and classifies updates by SemVer impact (major, minor, patch).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, parse, request

CACHE_TTL_DEFAULT = 86400  # 24 hours
USER_AGENT = "subactor-search-outdated/1.0"


@dataclass
class DeclaredDependency:
    name: str
    spec: str
    base_version: str | None
    ecosystem: str  # "pypi", "npm", "cargo"
    manifest_file: str
    section: str = "dependencies"


@dataclass
class OutdatedMatch:
    project: str
    name: str
    current: str
    latest: str
    spec: str
    bump_type: str  # "major", "minor", "patch"
    ecosystem: str
    manifest_file: str
    section: str


def get_cache_file() -> Path:
    try:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        cache_dir = base / "subactor-search"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / "dependency_versions_cache.json"
    except OSError:
        import tempfile
        fallback_dir = Path(tempfile.gettempdir()) / "subactor-search"
        try:
            fallback_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return fallback_dir / "dependency_versions_cache.json"


class VersionCache:
    """Persistent on-disk cache for package versions with TTL."""

    def __init__(self, cache_file: Path | None = None, ttl: int = CACHE_TTL_DEFAULT):
        self.cache_file = cache_file or get_cache_file()
        self.ttl = ttl
        self._entries: dict[str, dict] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        if self.cache_file.exists():
            try:
                data = json.loads(self.cache_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._entries = data
            except Exception:
                self._entries = {}

    def save(self) -> None:
        if not self._dirty:
            return
        try:
            temp_file = self.cache_file.with_suffix(".tmp")
            temp_file.write_text(json.dumps(self._entries, ensure_ascii=False, indent=2), encoding="utf-8")
            temp_file.replace(self.cache_file)
            self._dirty = False
        except Exception:
            pass

    def get(self, key: str) -> str | None:
        entry = self._entries.get(key)
        if not entry:
            return None
        cached_at = entry.get("cached_at", 0)
        if time.time() - cached_at > self.ttl:
            return None
        return entry.get("latest")

    def get_any(self, key: str) -> str | None:
        """Return cached version even if expired (for offline mode)."""
        entry = self._entries.get(key)
        return entry.get("latest") if entry else None

    def set(self, key: str, latest: str) -> None:
        self._entries[key] = {
            "latest": latest,
            "cached_at": time.time(),
        }
        self._dirty = True


def parse_semver_tuple(v: str) -> tuple[int, ...]:
    """Parse version string into tuple of non-negative integers."""
    clean = re.sub(r"^[^\d]*", "", v.strip())
    # Split on first non-numeric part (pre-release/build metadata)
    m = re.match(r"^(\d+(?:\.\d+)*)", clean)
    if not m:
        return (0,)
    parts = m.group(1).split(".")
    nums = []
    for p in parts:
        try:
            nums.append(int(p))
        except ValueError:
            nums.append(0)
    return tuple(nums)


def compare_versions(current_v: str, latest_v: str) -> tuple[bool, str]:
    """Compare current vs latest. Returns (is_outdated, bump_type)."""
    cur_parts = parse_semver_tuple(current_v)
    lat_parts = parse_semver_tuple(latest_v)

    # Pad with zeros to 3 elements for comparison (major.minor.patch)
    c_pad = cur_parts + (0,) * max(0, 3 - len(cur_parts))
    l_pad = lat_parts + (0,) * max(0, 3 - len(lat_parts))

    if l_pad <= c_pad:
        return False, "none"

    if l_pad[0] > c_pad[0]:
        return True, "major"
    if l_pad[1] > c_pad[1]:
        return True, "minor"
    return True, "patch"


def extract_base_version(spec: str) -> str | None:
    """Extract a base version candidate from constraint string."""
    if not spec:
        return None
    s = spec.strip()
    # Strip environment markers (e.g. ; python_version < '3.12')
    if ";" in s:
        s = s.split(";", 1)[0].strip()
    # Strip trailing comma constraints, e.g. ">=2.0.0, <3.0" -> ">=2.0.0"
    if "," in s:
        s = s.split(",", 1)[0].strip()
    # Strip operators: ^, ~, ~=, ==, >=, <=, >, <, =, @, v
    s = re.sub(r"^[~^><=@v\s]+", "", s).strip()
    # Extract version token
    m = re.match(r"^(\d+(?:\.\d+)*(?:[a-zA-Z0-9_\-\.]*))", s)
    if m:
        return m.group(1)
    return None


def fetch_latest_pypi(package_name: str, timeout: float = 3.5) -> str | None:
    """Fetch latest version of package from PyPI JSON API."""
    url = f"https://pypi.org/pypi/{parse.quote(package_name)}/json"
    req = request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("info", {}).get("version")
    except Exception:
        pass
    return None


def fetch_latest_npm(package_name: str, timeout: float = 3.5) -> str | None:
    """Fetch latest version of package from npm registry."""
    # Handle scoped packages @org/pkg -> @org%2Fpkg
    safe_pkg = package_name.replace("/", "%2F")
    url = f"https://registry.npmjs.org/{safe_pkg}/latest"
    req = request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("version")
    except Exception:
        pass
    return None


def fetch_latest_cargo(crate_name: str, timeout: float = 3.5) -> str | None:
    """Fetch latest version of crate from crates.io API."""
    url = f"https://crates.io/api/v1/crates/{parse.quote(crate_name)}"
    # crates.io strictly requires a meaningful User-Agent
    req = request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("crate", {}).get("max_version")
    except Exception:
        pass
    return None


def resolve_package_version(
    ecosystem: str,
    name: str,
    cache: VersionCache,
    offline: bool = False,
    timeout: float = 3.5,
) -> str | None:
    """Resolve latest package version via cache or upstream registry."""
    cache_key = f"{ecosystem}:{name.lower()}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    if offline:
        return cache.get_any(cache_key)

    latest = None
    if ecosystem == "pypi":
        latest = fetch_latest_pypi(name, timeout=timeout)
    elif ecosystem == "npm":
        latest = fetch_latest_npm(name, timeout=timeout)
    elif ecosystem == "cargo":
        latest = fetch_latest_cargo(name, timeout=timeout)

    if latest:
        cache.set(cache_key, latest)
    else:
        # Fall back to any stale cached version if network failed
        latest = cache.get_any(cache_key)
    return latest


def parse_pyproject_toml(path: Path) -> list[DeclaredDependency]:
    """Extract dependencies from pyproject.toml."""
    deps: list[DeclaredDependency] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return deps

    # 1. PEP 621: [project.dependencies]
    project = data.get("project", {})
    if isinstance(project, dict):
        raw_deps = project.get("dependencies", [])
        if isinstance(raw_deps, list):
            for item in raw_deps:
                if isinstance(item, str) and item.strip():
                    name, spec = split_python_requirement(item)
                    deps.append(DeclaredDependency(
                        name=name,
                        spec=spec,
                        base_version=extract_base_version(spec),
                        ecosystem="pypi",
                        manifest_file="pyproject.toml",
                        section="project.dependencies",
                    ))

        # [project.optional-dependencies]
        opt_deps = project.get("optional-dependencies", {})
        if isinstance(opt_deps, dict):
            for sec, items in opt_deps.items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, str) and item.strip():
                            name, spec = split_python_requirement(item)
                            deps.append(DeclaredDependency(
                                name=name,
                                spec=spec,
                                base_version=extract_base_version(spec),
                                ecosystem="pypi",
                                manifest_file="pyproject.toml",
                                section=f"project.optional-dependencies.{sec}",
                            ))

    # 2. Poetry: [tool.poetry.dependencies]
    poetry = data.get("tool", {}).get("poetry", {})
    if isinstance(poetry, dict):
        for sec_name in ("dependencies", "dev-dependencies"):
            sec_dict = poetry.get(sec_name, {})
            if isinstance(sec_dict, dict):
                for pkg_name, spec_val in sec_dict.items():
                    if pkg_name.lower() == "python":
                        continue
                    spec_str = spec_val if isinstance(spec_val, str) else (
                        spec_val.get("version", "") if isinstance(spec_val, dict) else ""
                    )
                    if spec_str:
                        deps.append(DeclaredDependency(
                            name=pkg_name,
                            spec=spec_str,
                            base_version=extract_base_version(spec_str),
                            ecosystem="pypi",
                            manifest_file="pyproject.toml",
                            section=f"tool.poetry.{sec_name}",
                        ))
    return deps


def split_python_requirement(req_str: str) -> tuple[str, str]:
    """Split a requirement line like 'pytest>=8.0.0, <9' into ('pytest', '>=8.0.0, <9')."""
    # Remove markers and comments
    clean = req_str.split("#")[0].strip()
    if ";" in clean:
        clean = clean.split(";", 1)[0].strip()
    m = re.match(r"^([A-Za-z0-9_.\-]+)(.*)$", clean)
    if m:
        name = m.group(1).strip()
        spec = m.group(2).strip()
        return name, spec
    return clean, ""


def parse_requirements_txt(path: Path) -> list[DeclaredDependency]:
    """Extract dependencies from requirements*.txt."""
    deps: list[DeclaredDependency] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return deps

    rel_name = path.name
    for line in lines:
        s = line.strip()
        if not s or s.startswith(("#", "-r", "--", "-e", "-i", "-f")):
            continue
        name, spec = split_python_requirement(s)
        if name and not name.startswith("."):
            deps.append(DeclaredDependency(
                name=name,
                spec=spec,
                base_version=extract_base_version(spec),
                ecosystem="pypi",
                manifest_file=rel_name,
                section="requirements",
            ))
    return deps


def parse_package_json(path: Path) -> list[DeclaredDependency]:
    """Extract dependencies from package.json."""
    deps: list[DeclaredDependency] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return deps

    sections = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
    for sec in sections:
        sec_data = data.get(sec, {})
        if isinstance(sec_data, dict):
            for pkg_name, spec_val in sec_data.items():
                if not isinstance(spec_val, str):
                    continue
                # Ignore workspace:, file:, link:, git: protocols
                if any(spec_val.startswith(proto) for proto in ("workspace:", "file:", "link:", "git:", "http:", "https:")):
                    continue
                deps.append(DeclaredDependency(
                    name=pkg_name,
                    spec=spec_val,
                    base_version=extract_base_version(spec_val),
                    ecosystem="npm",
                    manifest_file="package.json",
                    section=sec,
                ))
    return deps


def parse_cargo_toml(path: Path) -> list[DeclaredDependency]:
    """Extract dependencies from Cargo.toml."""
    deps: list[DeclaredDependency] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return deps

    sections = ("dependencies", "dev-dependencies", "build-dependencies")
    for sec in sections:
        sec_data = data.get(sec, {})
        if isinstance(sec_data, dict):
            for crate_name, val in sec_data.items():
                spec = ""
                if isinstance(val, str):
                    spec = val
                elif isinstance(val, dict):
                    spec = val.get("version", "")
                if spec:
                    deps.append(DeclaredDependency(
                        name=crate_name,
                        spec=spec,
                        base_version=extract_base_version(spec),
                        ecosystem="cargo",
                        manifest_file="Cargo.toml",
                        section=sec,
                    ))

    # [workspace.dependencies]
    ws_deps = data.get("workspace", {}).get("dependencies", {})
    if isinstance(ws_deps, dict):
        for crate_name, val in ws_deps.items():
            spec = ""
            if isinstance(val, str):
                spec = val
            elif isinstance(val, dict):
                spec = val.get("version", "")
            if spec:
                deps.append(DeclaredDependency(
                    name=crate_name,
                    spec=spec,
                    base_version=extract_base_version(spec),
                    ecosystem="cargo",
                    manifest_file="Cargo.toml",
                    section="workspace.dependencies",
                ))
    return deps


def extract_project_dependencies(repo_path: Path) -> list[DeclaredDependency]:
    """Extract all declared dependencies across manifests in repository root."""
    all_deps: list[DeclaredDependency] = []

    # Python pyproject.toml
    pyproject = repo_path / "pyproject.toml"
    if pyproject.is_file() and not pyproject.is_symlink():
        all_deps.extend(parse_pyproject_toml(pyproject))

    # Python requirements*.txt
    for req_file in sorted(repo_path.glob("requirements*.txt")):
        if req_file.is_file() and not req_file.is_symlink():
            all_deps.extend(parse_requirements_txt(req_file))

    # Node package.json
    pkg_json = repo_path / "package.json"
    if pkg_json.is_file() and not pkg_json.is_symlink():
        all_deps.extend(parse_package_json(pkg_json))

    # Rust Cargo.toml
    cargo_toml = repo_path / "Cargo.toml"
    if cargo_toml.is_file() and not cargo_toml.is_symlink():
        all_deps.extend(parse_cargo_toml(cargo_toml))

    return all_deps


def scan_fleet_dependencies(
    root: Path,
    project_pattern: str = "*",
    organizations: tuple[str, ...] = (),
) -> dict[str, list[DeclaredDependency]]:
    """Scan fleet repositories and collect declared dependencies."""
    fleet_deps: dict[str, list[DeclaredDependency]] = {}
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        return {}
    target_owner = None
    if "/" in project_pattern and not any(ch in project_pattern.split("/")[0] for ch in ("*", "?", "[")):
        target_owner = project_pattern.split("/", 1)[0]

    for owner_dir in sorted(root.iterdir()):
        if not owner_dir.is_dir() or owner_dir.is_symlink() or owner_dir.name.startswith("."):
            continue
        if target_owner and owner_dir.name != target_owner:
            continue
        if organizations and owner_dir.name not in organizations:
            continue
        for repo_dir in sorted(owner_dir.iterdir()):
            if not repo_dir.is_dir() or repo_dir.is_symlink():
                continue
            if not (repo_dir / ".git").exists():
                continue
            proj_id = f"{owner_dir.name}/{repo_dir.name}"
            if project_pattern != "*" and not fnmatch.fnmatch(proj_id, project_pattern):
                continue

            deps = extract_project_dependencies(repo_dir)
            if deps:
                fleet_deps[proj_id] = deps

    return fleet_deps


def scan_outdated_dependencies(
    root: Path,
    project_pattern: str = "*",
    organizations: tuple[str, ...] = (),
    ecosystem: str = "all",
    bump_type_filter: str = "all",
    workers: int = 8,
    offline: bool = False,
    cache_ttl: int = CACHE_TTL_DEFAULT,
) -> dict:
    """Find outdated dependencies across projects and ecosystems."""
    started_at = datetime.now(timezone.utc).isoformat()
    start_time = time.perf_counter()
    cache = VersionCache(ttl=cache_ttl)

    # 1. Discover declared dependencies across fleet
    fleet_deps = scan_fleet_dependencies(root, project_pattern, organizations)

    # Filter by ecosystem if requested
    if ecosystem != "all":
        for proj_id in list(fleet_deps.keys()):
            filtered = [d for d in fleet_deps[proj_id] if d.ecosystem == ecosystem]
            if filtered:
                fleet_deps[proj_id] = filtered
            else:
                del fleet_deps[proj_id]

    # 2. Collect unique (ecosystem, name) packages needing resolution
    unique_packages: dict[str, set[str]] = {"pypi": set(), "npm": set(), "cargo": set()}
    total_dep_declarations = 0
    for deps in fleet_deps.values():
        for d in deps:
            total_dep_declarations += 1
            if d.base_version:
                unique_packages[d.ecosystem].add(d.name)

    # 3. Resolve latest versions concurrently with thread pool
    tasks = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for eco, names in unique_packages.items():
            for name in names:
                tasks.append(pool.submit(resolve_package_version, eco, name, cache, offline))
        for t in as_completed(tasks):
            pass

    # Save any new cache entries
    cache.save()

    # 4. Compare declared vs latest and build outdated report
    outdated_results: list[dict] = []
    counts_by_type = {"major": 0, "minor": 0, "patch": 0}
    counts_by_eco = {"pypi": 0, "npm": 0, "cargo": 0}
    total_outdated = 0

    for proj_id, deps in sorted(fleet_deps.items()):
        proj_outdated: list[OutdatedMatch] = []
        for d in deps:
            if not d.base_version:
                continue
            cache_key = f"{d.ecosystem}:{d.name.lower()}"
            latest = cache.get(cache_key) or cache.get_any(cache_key)
            if not latest:
                continue
            is_outdated, bump = compare_versions(d.base_version, latest)
            if is_outdated:
                if bump_type_filter != "all" and bump != bump_type_filter:
                    continue
                match = OutdatedMatch(
                    project=proj_id,
                    name=d.name,
                    current=d.base_version,
                    latest=latest,
                    spec=d.spec,
                    bump_type=bump,
                    ecosystem=d.ecosystem,
                    manifest_file=d.manifest_file,
                    section=d.section,
                )
                proj_outdated.append(match)
                counts_by_type[bump] = counts_by_type.get(bump, 0) + 1
                counts_by_eco[d.ecosystem] = counts_by_eco.get(d.ecosystem, 0) + 1
                total_outdated += 1

        if proj_outdated:
            outdated_results.append({
                "project": proj_id,
                "outdated_count": len(proj_outdated),
                "packages": [asdict(m) for m in proj_outdated],
            })

    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)

    return {
        "schema": "subactor.search/outdated/v1",
        "scanned_at": started_at,
        "elapsed_ms": elapsed_ms,
        "fleet_root": str(root),
        "filter": {
            "project_pattern": project_pattern,
            "ecosystem": ecosystem,
            "bump_type": bump_type_filter,
            "offline": offline,
        },
        "summary": {
            "projects_scanned": len(fleet_deps),
            "projects_with_outdated": len(outdated_results),
            "dependencies_checked": total_dep_declarations,
            "unique_packages_checked": sum(len(s) for s in unique_packages.values()),
            "outdated_dependencies_total": total_outdated,
            "by_bump_type": counts_by_type,
            "by_ecosystem": counts_by_eco,
        },
        "results": outdated_results,
    }


def format_outdated_toon(report: dict) -> str:
    """Format report in Token-Oriented Object Notation (TOON)."""
    summ = report.get("summary", {})
    by_type = summ.get("by_bump_type", {})
    by_eco = summ.get("by_ecosystem", {})
    lines = [
        f"OUTDATED: projects={summ.get('projects_with_outdated')}/{summ.get('projects_scanned')} "
        f"total_outdated={summ.get('outdated_dependencies_total')} ms={report.get('elapsed_ms')}",
        f"BREAKDOWN: major={by_type.get('major', 0)} minor={by_type.get('minor', 0)} patch={by_type.get('patch', 0)} "
        f"pypi={by_eco.get('pypi', 0)} npm={by_eco.get('npm', 0)} cargo={by_eco.get('cargo', 0)}",
    ]
    for p in report.get("results", []):
        lines.append(f"PROJECT: {p['project']} count={p['outdated_count']}")
        for pkg in p.get("packages", []):
            lines.append(
                f"  PKG: {pkg['name']} {pkg['current']}->{pkg['latest']} "
                f"[{pkg['bump_type']}] eco={pkg['ecosystem']} file={pkg['manifest_file']}"
            )
    return "\n".join(lines)


def format_outdated_console(report: dict, summary_only: bool = False) -> str:
    """Format report for human-readable console output."""
    summ = report.get("summary", {})
    by_type = summ.get("by_bump_type", {})
    by_eco = summ.get("by_ecosystem", {})

    lines = [
        "📦 Raport przestarzałych bibliotek we flocie projektów",
        f"Czas wykonania: {report.get('elapsed_ms')} ms | Data: {report.get('scanned_at')}",
        f"Przeskanowano projektów: {summ.get('projects_scanned')} (z przestarzałymi: {summ.get('projects_with_outdated')})",
        f"Sprawdzono deklaracji: {summ.get('dependencies_checked')} (unikalnych paczek: {summ.get('unique_packages_checked')})",
        f"Wykryto przestarzałych zależności: {summ.get('outdated_dependencies_total')}",
        f"  - Typy aktualizacji: major={by_type.get('major', 0)}, minor={by_type.get('minor', 0)}, patch={by_type.get('patch', 0)}",
        f"  - Ekosystemy: PyPI={by_eco.get('pypi', 0)}, npm={by_eco.get('npm', 0)}, crates.io={by_eco.get('cargo', 0)}",
        "-" * 72,
    ]

    if summary_only:
        return "\n".join(lines)

    for p in report.get("results", []):
        lines.append(f"\n📂 {p['project']} ({p['outdated_count']} do aktualizacji):")
        for pkg in p.get("packages", []):
            bump_badge = f"[{pkg['bump_type'].upper()}]"
            eco_tag = f"({pkg['ecosystem']})"
            lines.append(
                f"  • {pkg['name']} {pkg['current']} → {pkg['latest']} {bump_badge} {eco_tag} w {pkg['manifest_file']}"
            )

    return "\n".join(lines)
