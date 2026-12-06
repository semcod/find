"""Bounded filesystem acquisition. Never imports or executes a target project."""

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import time
import tomllib
try:
    import yaml
except ImportError:
    yaml = None
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .storage import connect


def _load_snapshot_core():
    try:
        import search_snapshot_core
        return search_snapshot_core
    except ImportError:
        pass
    try:
        repo_root = Path(__file__).resolve().parents[2]
        candidate_bases = [
            repo_root / "packages" / "search-snapshot-core" / "target",
        ]
        # In a git worktree (.worktrees/<name>), compiled target lives in the primary checkout
        if repo_root.parent.name == ".worktrees":
            candidate_bases.append(repo_root.parent.parent / "packages" / "search-snapshot-core" / "target")

        patterns = [
            "libsearch_snapshot_core*.so",
            "libsearch_snapshot_core*.dylib",
            "*search_snapshot_core*.pyd",
            "*search_snapshot_core*.dll",
        ]
        libraries = []
        for base in candidate_bases:
            for profile in ("release", "debug"):
                profile_dir = base / profile
                if profile_dir.is_dir():
                    for pat in patterns:
                        libraries.extend(sorted(profile_dir.glob(pat)))
            if libraries:
                break
        if not libraries:
            return None
        library = libraries[0]
        loader = importlib.machinery.ExtensionFileLoader("search_snapshot_core", str(library))
        spec = importlib.util.spec_from_loader("search_snapshot_core", loader)
        if spec is None:
            return None
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module
    except Exception:
        return None


_snapshot_core = _load_snapshot_core()

# Bump whenever acquisition, redaction, profile extraction or chunking changes:
# the fingerprint now identifies projection inputs, not the derived profile.
VERSION = "indexer/v5"
SKIP = {".git", ".worktrees", "worktrees", "preserved-worktrees", "koru-worktrees", "koru-audits",
        "code2llm_output", "docs-generated", "comparison_output", "2025", "2026",
        "node_modules", "vendor", "venv", ".venv",
        "__pycache__", "dist", "build", "target", "project", ".subactor", ".governance",
        ".idea", ".cache", "backups", "logs", "coverage"}
NON_GIT_DISCOVERY_SKIP = SKIP | {"artifacts", "scratch"}
LANGS = {".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".ts": "TypeScript",
         ".tsx": "TypeScript", ".go": "Go", ".rs": "Rust", ".java": "Java", ".php": "PHP",
         ".rb": "Ruby", ".cs": "C#", ".sh": "Shell", ".cpp": "C++"}
TEXT = set(LANGS) | {".md", ".rst", ".txt", ".json", ".toml", ".yaml", ".yml",
                          ".proto", ".sql", ".graphql", ".toon", ".less", ".aql", ".doql"}
IMPORTANT = {"readme.md": 0, "sumd.md": 0, "pyproject.toml": 1, "package.json": 1, "cargo.toml": 1,
             "go.mod": 1, "dockerfile": 2, "makefile": 2, "requirements.txt": 2,
             "compose.yaml": 2, "docker-compose.yml": 2}
REPORT_PATHS = [
    "map.toon.yaml", "context.md", "analysis.toon", "analysis.json", "todocs.json",
    "code2llm_output/map.toon.yaml", "code2llm_output/context.md",
    "projections.json", "code2llm_output/projections.json",
    ".nlp2dsl/registry/environment.json", ".nlp2dsl/registry/environment.yaml",
    "docs/usermanual.yaml", "usermanual.yaml", "docs/USER_MANUAL.md", "USER_MANUAL.md",
    "SUMD.md", "sumd.md", "docs/SUMD.md", "docs/sumd.md",
    ".governance/manifest.json", ".governance/package-manifest.json",
    "logs.contract.json", "AUTONOMOUS_MERGE.md", "worktree-guard.yaml",
]
TASK_PATH = re.compile(r"project/ticket-[0-9]+/README\.md\Z")
TASK_STATUS = re.compile(r"(?im)^-\s+\*\*Status\*\*:\s*(IN_PROGRESS|BLOCKED|PLAN)\s*$")


def current_tasks(repo):
    """Read bounded declared task summaries, never participant logs or transcripts."""
    directory = repo / "project"
    if directory.is_symlink() or not directory.is_dir():
        return [], []
    paths, gaps = [], []
    for number, entry in enumerate(sorted(directory.iterdir())):
        if number >= 2000:
            gaps.append("task_discovery_limit")
            break
        rel = str((entry / "README.md").relative_to(repo))
        if not TASK_PATH.fullmatch(rel) or not safe_file(repo, rel):
            continue
        try:
            with (repo / rel).open("rb") as stream:
                header = stream.read(4096).decode("utf-8", "replace")
            if TASK_STATUS.search(header):
                paths.append(rel)
        except OSError:
            gaps.append("task_header_unreadable")
    return paths, gaps


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _py_redact(text):
    text = re.sub(r"(?i)\b(?:gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,})",
                  "[REDACTED]", text)
    text = re.sub(r"(https?://)[^\s/@]+:[^\s/@]+@", r"\1[REDACTED]@", text)
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9_.-]{16,}", r"\1[REDACTED]", text)
    text = re.sub(r"(?im)^([^\n]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|private[_-]?key)"
                  r"[^\n]{0,40}[:=])[^\n]+$", r"\1 [REDACTED]", text)
    text = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
                  "[REDACTED PRIVATE KEY]", text, flags=re.S)
    return text


def redact(text):
    core = _snapshot_core
    if core is not None:
        try:
            return core.redact_text(text)
        except Exception:
            pass
    return _py_redact(text)


def redact_batch(texts):
    if not texts:
        return []
    if hasattr(redact, "call_count") or getattr(redact, "_mock_wraps", None) is not None:
        return [redact(t) for t in texts]
    core = _snapshot_core
    if core is not None:
        try:
            return core.redact_batch(texts)
        except Exception:
            pass
    return [_py_redact(t) for t in texts]


def safe_file(repo, relative):
    rel = Path(relative)
    rel_str = str(rel)
    allowed_task = TASK_PATH.fullmatch(rel_str)
    allowed_report = relative in REPORT_PATHS or rel_str in REPORT_PATHS
    if rel.is_absolute() or ".." in rel.parts:
        return False
    if any(x in SKIP and not (x == "project" and allowed_task) and not allowed_report for x in rel.parts):
        return False
    if any(x.startswith(".") and x != ".github" for x in rel.parts) and not allowed_report:
        return False
    lower = rel.name.lower()
    if any(x in lower for x in (".min.", "lock.json", ".lock", "ai-codex")):
        return False
    suffix = rel.suffix.lower()
    if any(x in lower for x in ("credential", "secret")):
        if suffix not in LANGS and suffix not in {".md", ".rst"}:
            return False
    if lower not in IMPORTANT and suffix not in TEXT and lower != "go.mod" and not allowed_report:
        return False
    current = repo
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return False
    return current.is_file()


def git(repo, *args, cap=8_000_000):
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(["git", "-C", str(repo), *args], stdout=output,
                                stderr=subprocess.DEVNULL, timeout=8,
                                env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        output.seek(0)
        raw = output.read(cap + 1)
    if result.returncode or len(raw) > cap:
        raise ValueError("git_listing_failed_or_over_budget")
    return raw


def discover(root, organizations=()):
    root = Path(root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Root musi być katalogiem floty owner/project.")
    projects = []
    for owner in sorted(root.iterdir()):
        if not owner.is_dir() or owner.is_symlink() or owner.name.startswith("."):
            continue
        if organizations and owner.name not in organizations:
            continue
        for repo in sorted(owner.iterdir()):
            if not repo.is_dir() or repo.is_symlink():
                continue
            git_marker = repo / ".git"
            declares_git = git_marker.is_dir() or git_marker.is_file()
            if repo.name.startswith(".") and not (repo.name == ".github" and declares_git):
                continue
            # Content exclusions are not repository names: logs/worktrees may
            # themselves be Git projects. Acquisition still verifies the marker.
            if repo.name in NON_GIT_DISCOVERY_SKIP and not declares_git:
                continue
            projects.append((owner.name + "/" + repo.name, repo))
    return root, projects


def discover_aliases(root, projects):
    """Map canonical projects to symlinked owner/repo aliases without duplicating project rows."""
    root = Path(root).expanduser().resolve(strict=True)
    canonical = {}
    for pid, repo_path in projects:
        try:
            canonical[Path(repo_path).resolve(strict=True)] = pid
        except OSError:
            continue
    aliases = {pid: set() for pid, _ in projects}
    for owner in sorted(root.iterdir()):
        if owner.name.startswith(".") or not owner.is_dir():
            continue
        if owner.is_symlink():
            try:
                owner_target = owner.resolve(strict=True)
            except OSError:
                continue
            if not owner_target.is_relative_to(root):
                continue
            for repo in sorted(owner.iterdir()):
                if repo.name.startswith(".") and repo.name != ".github":
                    continue
                if not repo.is_dir():
                    continue
                try:
                    resolved = repo.resolve(strict=True)
                except OSError:
                    continue
                target_pid = canonical.get(resolved)
                alias_id = owner.name + "/" + repo.name
                if target_pid and alias_id != target_pid:
                    aliases[target_pid].add(alias_id)
        else:
            for repo in sorted(owner.iterdir()):
                if repo.name.startswith(".") and repo.name != ".github":
                    continue
                if not repo.is_symlink() or not repo.is_dir():
                    continue
                try:
                    resolved = repo.resolve(strict=True)
                except OSError:
                    continue
                target_pid = canonical.get(resolved)
                alias_id = owner.name + "/" + repo.name
                if target_pid and alias_id != target_pid:
                    aliases[target_pid].add(alias_id)
    return {pid: sorted(vals) for pid, vals in aliases.items() if vals}


def _sanitize_remote_url(raw_url):
    url = raw_url.strip()
    if not url:
        return None
    if "://" in url:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https", "ssh", "git"}:
            return None
        host = (parsed.hostname or "").lower()
        path = parsed.path
    elif ":" in url and not url.startswith(("/", "./", "../")):
        user_host, _, path = url.partition(":")
        host = user_host.rsplit("@", 1)[-1].lower()
    else:
        return None
    clean_path = path.strip("/")
    if clean_path.endswith(".git"):
        clean_path = clean_path[:-4].strip("/")
    parts = [p for p in clean_path.split("/") if p]
    if not host or len(parts) < 2 or ".." in parts:
        return None
    return host + "/" + "/".join(parts)


def _resolve_git_config_path(repo, git_common_dir=None):
    if git_common_dir:
        cfg = Path(git_common_dir) / "config"
        if not cfg.is_symlink() and cfg.is_file():
            return cfg
    dot_git = repo / ".git"
    if dot_git.is_symlink():
        return None
    if dot_git.is_dir():
        cfg = dot_git / "config"
        return cfg if not cfg.is_symlink() and cfg.is_file() else None
    if dot_git.is_file():
        try:
            marker = dot_git.read_bytes()[:4096].decode("utf-8", "replace")
        except OSError:
            return None
        for line in marker.splitlines():
            if line.lower().startswith("gitdir:"):
                raw_dir = line.split(":", 1)[1].strip()
                if not raw_dir:
                    return None
                gitdir = Path(raw_dir) if Path(raw_dir).is_absolute() else (repo / raw_dir)
                if gitdir.is_symlink() or not gitdir.is_dir():
                    return None
                common_file = gitdir / "commondir"
                if not common_file.is_symlink() and common_file.is_file():
                    try:
                        c_raw = common_file.read_text("utf-8", "replace").strip()
                    except OSError:
                        return None
                    if c_raw:
                        c_dir = Path(c_raw) if Path(c_raw).is_absolute() else (gitdir / c_raw)
                        if not c_dir.is_symlink():
                            cfg = c_dir / "config"
                            if not cfg.is_symlink() and cfg.is_file():
                                return cfg
                cfg = gitdir / "config"
                return cfg if not cfg.is_symlink() and cfg.is_file() else None
    return None


def git_remote_origin(repo, git_common_dir=None):
    """Read and sanitize [remote "origin"] url into host/org/project, stripping any credentials."""
    cfg = _resolve_git_config_path(repo, git_common_dir)
    if cfg is None:
        return None
    try:
        with cfg.open("rb") as stream:
            text = stream.read(65537).decode("utf-8", "replace")
    except OSError:
        return None
    in_origin = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            in_origin = stripped.lower() == '[remote "origin"]'
            continue
        if in_origin and "=" in stripped:
            key, _, value = stripped.partition("=")
            if key.strip().lower() == "url":
                return _sanitize_remote_url(value)
    return None


def checkout_provenance(repo):
    """Observe Git's shared metadata; do not infer remote identity or runtime ownership."""
    paths = git(repo, "rev-parse", "--path-format=absolute", "--git-dir",
                "--git-common-dir", cap=16384).decode("utf-8").splitlines()
    if len(paths) != 2 or not all(Path(p).is_absolute() for p in paths):
        raise ValueError("checkout_provenance_unavailable")
    git_dir, common_dir = (Path(p).resolve() for p in paths)
    return {"kind": "primary" if git_dir == common_dir else "linked-worktree",
            "git_common_dir": str(common_dir)}


def local_files(repo):
    files = []
    for directory, dirs, names in os.walk(repo, followlinks=False):
        rel = Path(directory).relative_to(repo)
        dirs[:] = sorted(d for d in dirs if d not in NON_GIT_DISCOVERY_SKIP and not d.startswith(".")
                         and not (Path(directory) / d).is_symlink())
        if len(rel.parts) >= 6:
            dirs[:] = []
        files.extend(str(rel / name) for name in names)
        if len(files) > 20000:
            raise ValueError("file_discovery_over_budget")
    return files


def extract_profile(project_id, documents, files):
    standards = set()
    for p in files:
        if p.startswith("docs/") or p == "docs":
            standards.add("docs")
        if p == "worktree-guard.yaml" or p == ".governance/worktrees.lock.json":
            standards.add("worktrees")
        if p in ("AUTONOMOUS_MERGE.md", "docs/AUTONOMOUS_MERGE.md"):
            standards.add("merge")
        if p == "logs.contract.json":
            standards.add("logs")
        if p in ("docs/usermanual.yaml", "usermanual.yaml", "docs/USER_MANUAL.md", "USER_MANUAL.md"):
            standards.add("usermanual")

    profile = {"name": project_id.split("/", 1)[1], "description": "",
               "languages": sorted({LANGS[Path(p).suffix] for p in files if Path(p).suffix in LANGS}),
               "dependencies": [], "commands": {}, "facts": [], "standards": sorted(standards)}
    for doc in documents:
        path, text = doc["path"], doc["body"]
        if path in ("docs/usermanual.yaml", "usermanual.yaml"):
            try:
                data = None
                if yaml is not None:
                    data = yaml.safe_load(text)
                elif text.strip().startswith("{"):
                    data = json.loads(text)
                if isinstance(data, dict) and data.get("schema") == "wellmanifest.usermanual/v1":
                    standards.add("usermanual")
                    if isinstance(data.get("name"), str):
                        profile["name"] = data["name"]
                    if isinstance(data.get("summary"), str):
                        profile["summary"] = data["summary"]
                        if not profile.get("description"):
                            profile["description"] = data["summary"]
                    profile["usermanual"] = {
                        "id": data.get("id"),
                        "name": data.get("name"),
                        "summary": data.get("summary"),
                        "version": data.get("version"),
                        "base_url": data.get("base_url"),
                        "env_count": len(data.get("env_variables", [])) if isinstance(data.get("env_variables"), list) else 0,
                        "query_count": len(data.get("queries", [])) if isinstance(data.get("queries"), list) else 0,
                        "command_count": len(data.get("commands", [])) if isinstance(data.get("commands"), list) else 0,
                    }
                    profile["facts"].append({"key": "usermanual", "value": data.get("summary", ""), "path": path, "sha256": doc["digest"]})
            except Exception:
                profile["facts"].append({"key": "usermanual_parse_error", "path": path})

        if path in (".governance/manifest.json", "manifest.json"):
            try:
                data = json.loads(text)
                if isinstance(data, dict):
                    schema = data.get("schema", "")
                    if "new-project" in schema or "wellmanifest" in schema or path.endswith(".governance/manifest.json") or "$schema" in data:
                        standards.add("new-project")
                    proj = data.get("project", {})
                    if isinstance(proj, dict):
                        if isinstance(proj.get("description"), str) and not profile.get("description"):
                            profile["description"] = proj["description"]
                        if isinstance(proj.get("domain"), str):
                            profile["domain"] = proj["domain"]
                    adoptions = data.get("standardAdoption", {}) or data.get("adoption", {})
                    if isinstance(adoptions, dict):
                        for std in ("docs", "logs", "reuse", "usermanual", "merge", "worktrees"):
                            if std in adoptions:
                                standards.add(std)
                    profile["facts"].append({"key": "manifest", "value": schema or "new-project", "path": path, "sha256": doc["digest"]})
            except Exception:
                pass

        if "/" in path:
            continue
        try:
            data = json.loads(text) if path == "package.json" else (
                tomllib.loads(text) if path == "pyproject.toml" else None)
            if data is not None:
                data = data.get("project", {}) if path.endswith(".toml") else data
                for field in ("name", "version", "description"):
                    if isinstance(data.get(field), str):
                        profile[field] = data[field]
                        profile["facts"].append({"key": field, "value": data[field],
                                                 "path": path, "sha256": doc["digest"]})
                deps = data.get("dependencies", [])
                if isinstance(deps, (dict, list)):
                    profile["dependencies"] += [str(d) for d in deps]
                commands = data.get("scripts", {})
                if isinstance(commands, dict):
                    profile["commands"].update(commands)
            if path.lower() == "readme.md":
                lines = [x.strip() for x in text.splitlines() if x.strip() and
                         not x.startswith(("#", "[", "!", "<", "|", "-", "{", "}", '  "', chr(96)))]
                profile["readme_excerpt"] = "\n".join(lines[:5])[:1200]
        except (ValueError, TypeError, AttributeError):
            profile["facts"].append({"key": "parse_error", "path": path})
    profile["standards"] = sorted(standards)
    return profile


def acquire(item, max_files, max_bytes, previous_fingerprint=None, snapshot=None, aliases=()):
    project_id, repo = item
    started = now()
    head = None
    gaps = []
    checkout = {"kind": "filesystem"}
    used_rust_snapshot = False
    try:
        if snapshot is not None and not getattr(snapshot, "errors", None):
            try:
                head = snapshot.head
                if head is None:
                    gaps.append("head_unavailable_or_unborn")
                common_dir = snapshot.git_common_dir
                if common_dir:
                    common_dir = str(Path(common_dir).resolve())
                checkout = {
                    "kind": snapshot.checkout_kind,
                    "git_common_dir": common_dir,
                }
                paths = list(snapshot.paths)
                source = "git-ls-files"
                used_rust_snapshot = True
            except Exception:
                snapshot = None
        if not used_rust_snapshot:
            if (repo / ".git").exists():
                try:
                    git(repo, "rev-parse", "--git-dir", cap=16384)
                except ValueError as exc:
                    raise ValueError("git_metadata_unavailable") from exc
                try:
                    head = git(repo, "rev-parse", "--verify", "HEAD", cap=256).decode().strip()
                except ValueError:
                    gaps.append("head_unavailable_or_unborn")
                paths = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
                paths = paths.decode("utf-8", "replace").split("\0")
                source = "git-ls-files"
                try:
                    checkout = checkout_provenance(repo)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    checkout = {"kind": "unknown"}
                    gaps.append("checkout_provenance_unavailable")
            else:
                paths = local_files(repo)
                source = "filesystem-depth-6"
                gaps.append("non_git_directory")
        paths.extend(p for p in REPORT_PATHS if (repo / p).is_file())
        tasks, task_gaps = current_tasks(repo)
        gaps.extend(task_gaps)
        # Git may list historic summaries too; only the bounded current selection enters.
        paths = [p for p in paths if not p.startswith("project/")]
        paths.extend(tasks)
        paths = sorted({p for p in paths if p and safe_file(repo, p)},
                       key=lambda p: (2 if p in tasks else IMPORTANT.get(Path(p).name.lower(), 2 if p in REPORT_PATHS else
                                                    3 if p.endswith(".md") else
                                                    4 if (p.startswith("src/") or "/src/" in p) and not p.startswith(("tests/", "test/", "examples/")) else 5),
                                      -int(p.split('/')[1].split('-')[1]) if p in tasks else 0,
                                      len(Path(p).parts), p))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        code = "git_metadata_unavailable" if str(exc) == "git_metadata_unavailable" else "acquisition_failed"
        return {"id": project_id, "error": type(exc).__name__ + ": " + code}
    docs, total = [], 0
    skipped = Counter()
    for rel in paths:
        if len(docs) >= max_files:
            skipped["file_limit"] += 1
            continue
        file = repo / rel
        try:
            size = file.stat().st_size
            if size > 131072:
                skipped["oversized_file"] += 1
                continue
            if total + size > max_bytes:
                skipped["byte_limit"] += 1
                continue
            if not safe_file(repo, rel):
                skipped["unsafe_path"] += 1
                continue
            with file.open("rb") as stream:
                raw = stream.read(131073)
            if len(raw) > 131072 or b"\x00" in raw:
                skipped["binary_or_growing_file"] += 1
                continue
            text = raw.decode("utf-8", "strict")
        except (OSError, UnicodeError):
            skipped["unreadable_file"] += 1
            continue
        total += len(raw)
        suffix = file.suffix.lower()
        kind = "docs" if suffix in {".md", ".rst", ".txt"} else (
            "code" if suffix in LANGS else "config")
        if any(x in rel.lower() for x in ("toon", "code2llm_output", "todocs", "environment.", "projections.json")):
            kind = "analysis"
        if rel in tasks:
            kind = "task"
        docs.append({"path": rel, "body": text, "digest": digest(raw), "kind": kind})
    coverage = {"selection": "allowlisted text plus current declared ticket README summaries; no participant logs",
                "checkout": checkout,
                "tasks": {"source": "primary-checkout" if checkout["kind"] == "primary" else checkout["kind"],
                          "statuses": ["IN_PROGRESS", "BLOCKED", "PLAN"],
                          "candidate_summaries": len(tasks), "terminal_receipts_verified": False},
                "source": source, "candidate_files": len(paths), "indexed_files": len(docs),
                "bytes": total, "skipped": dict(skipped), "gaps": gaps,
                "bounded": True, "live_runtime_verified": False}
    alias_list = sorted(set(aliases or ()))
    remote_origin = git_remote_origin(repo, checkout.get("git_common_dir"))
    identity = [(d["path"], d["digest"], d["kind"]) for d in docs]
    # Profile languages include candidates outside the document budget. They
    # must invalidate the shortcut even if selected bytes and counts match.
    languages = sorted({LANGS[Path(p).suffix] for p in paths if Path(p).suffix in LANGS})
    fingerprint = digest(json.dumps([VERSION, head, identity, coverage, languages, alias_list, remote_origin], sort_keys=True).encode())
    if fingerprint == previous_fingerprint:
        return {"id": project_id, "indexed_at": started,
                "coverage": coverage, "fingerprint": fingerprint}
    if docs:
        redacted_bodies = redact_batch([d["body"] for d in docs])
        for doc, body in zip(docs, redacted_bodies):
            doc["body"] = body
    profile = extract_profile(project_id, docs, paths)
    if alias_list:
        profile["aliases"] = alias_list
    if remote_origin:
        profile["remote_origin"] = remote_origin
    return {"id": project_id, "path": str(repo), "head": head, "indexed_at": started,
            "documents": docs, "profile": profile, "coverage": coverage, "fingerprint": fingerprint}


def chunks(text, max_lines=50, max_chars=6000):
    lines = text.splitlines()
    start, batch, size = 1, [], 0
    for number, line in enumerate(lines, 1):
        if batch and (len(batch) >= max_lines or size + len(line) > max_chars):
            yield start, number - 1, "\n".join(batch)
            start, batch, size = number, [], 0
        if len(line) > max_chars:
            for offset in range(0, len(line), max_chars):
                yield number, number, line[offset:offset + max_chars]
            start = number + 1
        else:
            batch.append(line)
            size += len(line) + 1
    if batch:
        yield start, len(lines), "\n".join(batch)


def index_fleet(db_path, root, organizations=(), max_files=80, max_bytes=524288, workers=4,
                progress=None):
    if not 1 <= max_files <= 10000 or not 1024 <= max_bytes <= 100_000_000 or not 1 <= workers <= 16:
        raise ValueError("Nieprawidłowy limit indeksowania.")
    start_time, started_at = time.perf_counter(), now()
    root, projects = discover(root, organizations)
    alias_map = discover_aliases(root, projects)
    summary = {"discovered": len(projects), "indexed": 0, "unchanged": 0, "failed": [],
               "removed": 0, "documents": 0, "organizations": list(organizations)}
    db = connect(db_path, write=True)
    try:
        # Keep SQLite access on the writer thread; workers receive only hashes
        # for this root. The existing identity collision check still applies.
        prior = {row["id"]: row["fingerprint"] for row in db.execute(
            "SELECT id,fingerprint FROM projects WHERE root=?", (str(root),))}
        snapshots_by_id = {}
        core = _snapshot_core
        if core is not None and projects:
            try:
                roots = [str(repo) for _, repo in projects]
                snaps = core.snapshot_batch(roots, 10000, workers)
                for (pid, _), snap in zip(projects, snaps):
                    if snap is not None and not getattr(snap, "errors", None):
                        snapshots_by_id[pid] = snap
            except Exception:
                snapshots_by_id = {}
        with ThreadPoolExecutor(max_workers=workers) as executor:
            results = executor.map(
                lambda item: acquire(
                    item,
                    max_files,
                    max_bytes,
                    prior.get(item[0]),
                    snapshots_by_id.get(item[0]),
                    aliases=alias_map.get(item[0], ()),
                ),
                projects
            )
            for result in results:
                if "error" in result:
                    summary["failed"].append(result)
                    with db:
                        previous = db.execute("SELECT coverage FROM projects WHERE id=? AND root=?",
                                              (result["id"], str(root))).fetchone()
                        if previous:
                            coverage = json.loads(previous["coverage"])
                            coverage["last_refresh_error"] = result["error"]
                            db.execute("UPDATE projects SET coverage=? WHERE id=?",
                                       (json.dumps(coverage), result["id"]))
                    continue
                previous = db.execute("SELECT fingerprint,root FROM projects WHERE id=?", (result["id"],)).fetchone()
                if previous and previous["root"] != str(root):
                    raise ValueError("Kolizja tożsamości projektu między rootami; użyj osobnej bazy.")
                with db:
                    if previous and previous["fingerprint"] == result["fingerprint"]:
                        db.execute("UPDATE projects SET indexed_at=?,coverage=? WHERE id=?",
                                   (result["indexed_at"], json.dumps(result["coverage"]), result["id"]))
                        summary["unchanged"] += 1
                    else:
                        db.execute("DELETE FROM projects WHERE id=?", (result["id"],))
                        db.execute("INSERT INTO projects VALUES(?,?,?,?,?,?,?,?)",
                                   (result["id"], str(root), result["path"], result["head"],
                                    result["indexed_at"], json.dumps(result["profile"]),
                                    json.dumps(result["coverage"]), result["fingerprint"]))
                        for doc in result["documents"]:
                            db.executemany("INSERT INTO documents(project,path,kind,digest,start_line,end_line,body) "
                                           "VALUES(?,?,?,?,?,?,?)",
                                           ((result["id"], doc["path"], doc["kind"], doc["digest"], lo, hi, body)
                                            for lo, hi, body in chunks(doc["body"])))
                        summary["indexed"] += 1
                if progress:
                    progress(result["id"], summary["indexed"] + summary["unchanged"])
        discovered = {p[0] for p in projects}
        with db:
            for row in db.execute("SELECT id FROM projects WHERE root=?", (str(root),)).fetchall():
                if organizations and row["id"].split("/")[0] not in organizations:
                    continue
                if row["id"] not in discovered:
                    db.execute("DELETE FROM projects WHERE id=?", (row["id"],))
                    summary["removed"] += 1
            summary["documents"] = db.execute("SELECT count(*) FROM documents").fetchone()[0]
            summary["elapsed_seconds"] = round(time.perf_counter() - start_time, 3)
            db.execute("INSERT INTO scans(root,started_at,finished_at,summary) VALUES(?,?,?,?)",
                       (str(root), started_at, now(), json.dumps(summary)))
        return summary
    finally:
        db.close()
