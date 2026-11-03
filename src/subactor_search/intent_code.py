"""On-the-fly code intent extraction integrating autogrammar/code2schema and AST analysis.

Extracts CQRS roles (Command, Query, Orchestrator), function docstrings,
side-effects, and capabilities directly from repository source code on the fly.
"""

from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path
from typing import Any

from .intent_adapters import adapt_code_intents_to_records

logger = logging.getLogger(__name__)

# Search paths for autogrammar/code2schema
CODE2SCHEMA_CANDIDATE_PATHS = [
    Path("/home/tom/github/autogrammar/code2schema"),
    Path(__file__).resolve().parent.parent.parent.parent / "autogrammar" / "code2schema",
]


def _try_import_code2schema():
    """Attempt to import code2schema, adding candidate path if needed."""
    try:
        import code2schema  # type: ignore
        return code2schema
    except ImportError:
        pass

    for candidate in CODE2SCHEMA_CANDIDATE_PATHS:
        if candidate.exists() and (candidate / "code2schema").exists():
            import sys
            candidate_str = str(candidate)
            if candidate_str not in sys.path:
                sys.path.insert(0, candidate_str)
            try:
                import code2schema  # type: ignore
                return code2schema
            except ImportError:
                continue
    return None


def _classify_cqrs_role(name: str, docstring: str | None, calls: list[str]) -> str:
    """Classify function into CQRS role: command, query, orchestrator, or unknown."""
    lower_name = name.lower()
    doc_lower = (docstring or "").lower()
    
    # Query prefixes & keywords
    if any(lower_name.startswith(p) for p in ("get_", "is_", "has_", "find_", "search_", "list_", "read_", "check_", "detect_", "resolve_")):
        if any(c in calls for c in ("run", "execute", "Popen", "call", "send", "post", "drive")):
            return "orchestrator"
        return "query"

    # Command prefixes & keywords
    if any(lower_name.startswith(p) for p in ("set_", "save_", "update_", "delete_", "remove_", "write_", "create_", "add_", "apply_", "insert_", "append_")):
        return "command"

    # Orchestrator prefixes & keywords
    if any(lower_name.startswith(p) for p in ("run_", "execute_", "start_", "launch_", "drive_", "dispatch_", "bootstrap_", "orchestrate_")):
        return "orchestrator"

    if any(k in doc_lower for k in ("persist", "modify", "mutate", "writes", "updates", "creates")):
        return "command"
    if any(k in doc_lower for k in ("returns", "reads", "checks", "verifies", "queries")):
        return "query"
    if any(k in doc_lower for k in ("orchestrates", "coordinates", "drives", "launches", "runs")):
        return "orchestrator"

    if len(calls) > 4:
        return "orchestrator"
    return "query" if "return" in doc_lower else "unknown"


def _detect_side_effects(calls: list[str]) -> list[str]:
    effects = set()
    for call in calls:
        c_lower = call.lower()
        if any(k in c_lower for k in ("write", "open", "unlink", "mkdir", "rmdir", "remove", "chmod")):
            effects.add("filesystem")
        elif any(k in c_lower for k in ("http", "request", "get", "post", "socket", "connect", "urllib")):
            effects.add("network")
        elif any(k in c_lower for k in ("system", "popen", "subprocess", "call", "kill", "spawn", "environ")):
            effects.add("system")
        elif any(k in c_lower for k in ("execute", "commit", "cursor", "db", "sql")):
            effects.add("database")
    return sorted(effects)


def _ast_extract_module(path: Path) -> dict[str, Any] | None:
    """Lightweight built-in AST extractor for a Python module."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text, filename=str(path))
    except Exception:
        return None

    functions = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            docstring = ast.get_docstring(node)
            calls = []
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    if isinstance(child.func, ast.Name):
                        calls.append(child.func.id)
                    elif isinstance(child.func, ast.Attribute):
                        calls.append(child.func.attr)

            role = _classify_cqrs_role(node.name, docstring, calls)
            side_effects = _detect_side_effects(calls)
            functions.append({
                "name": node.name,
                "role": role,
                "docstring": docstring,
                "calls": calls[:16],
                "side_effects": side_effects,
                "is_async": isinstance(node, ast.AsyncFunctionDef),
                "line": getattr(node, "lineno", 1),
            })

    return {
        "path": str(path),
        "functions": functions,
    }


EXCLUDE_DIRS = frozenset({
    "venv", ".venv", "node_modules", ".git", ".idea", ".cursor",
    "dist", "build", "tests", "test", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".code2llm_cache", ".worktrees",
})


def _collect_py_files(repo_root: Path, max_files: int = 64) -> list[Path]:
    """Fast, safe collection of Python source files skipping non-product directories."""
    import os
    if repo_root.is_file() and repo_root.suffix == ".py":
        return [repo_root]
    py_files = []
    # If src/ exists, search under src/ first
    search_root = repo_root / "src" if (repo_root / "src").is_dir() else repo_root
    for root, dirs, files in os.walk(search_root):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for f in files:
            if f.endswith(".py") and not f.startswith("."):
                py_files.append(Path(root) / f)
                if len(py_files) >= max_files:
                    return py_files
    return py_files


def filter_code_intents(
    records: list[dict[str, Any]],
    role: str | None = None,
    stage: str | None = None,
) -> list[dict[str, Any]]:
    """Filter extracted code intent records by CQRS role and/or pipeline stage."""
    filtered = records
    if role:
        role_lower = role.strip().lower()
        role_tag = f"cqrs.{role_lower}"
        filtered = [
            r for r in filtered
            if role_tag in r.get("capabilities", []) or role_lower in r.get("capabilities", [])
        ]
    if stage:
        stage_lower = stage.strip().lower()
        filtered = [
            r for r in filtered
            if r.get("stage", "").lower() == stage_lower
        ]
    return filtered


def format_code_intents_toon(result: dict[str, Any]) -> str:
    """Format extracted code intents as compact Token-Oriented Object Notation (TOON)."""
    records = result.get("records", [])
    lines = [
        "# toon: subactor.search/code-intents/v1",
        f"path: {result.get('path', '')}",
    ]
    if result.get("role_filter"):
        lines.append(f"role_filter: {result['role_filter']}")
    if result.get("stage_filter"):
        lines.append(f"stage_filter: {result['stage_filter']}")
    lines.extend([
        f"modules_count: {result.get('modules_count', 0)}",
        f"records_count: {len(records)}",
        "R[",
    ])
    for r in records:
        target = r.get("target", {})
        sym = target.get("symbol", "")
        fpath = target.get("reported_file", "").split("/")[-1]
        caps = ",".join(r.get("capabilities", []))
        eff = ",".join(r.get("effects", []))
        stage = r.get("stage", "")
        desc = r.get("description", "").replace("\n", " ").strip()[:60]
        lines.append(f"  sym: {sym} | stage: {stage} | caps: [{caps}] | eff: [{eff}] | file: {fpath} | desc: {desc}")
    lines.append("]")
    return "\n".join(lines)


def extract_from_function_toon(toon_path: Path, max_modules: int = 32, max_functions: int = 128) -> dict[str, Any] | None:
    """Extract code intents from a code2logic function.toon file."""
    try:
        text = Path(toon_path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    modules = []
    cur_mod = None
    cur_funcs: list[dict[str, Any]] = []
    total_funcs = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith(".py:") or (stripped.endswith(":") and ".py" in stripped):
            if cur_mod and cur_funcs:
                modules.append({"path": cur_mod, "functions": cur_funcs[:max_functions]})
                total_funcs += len(cur_funcs)
                if len(modules) >= max_modules or total_funcs >= max_functions:
                    break
            cur_mod = stripped.rstrip(":")
            cur_funcs = []
        elif cur_mod and re.match(r"^\s*\d+,", line):
            m = re.match(r"^\s*(\d+),\s*\"?([^\",]+)\"?,\s*(.*)$", line)
            if m:
                lineno = int(m.group(1))
                name = m.group(2).strip().split()[0]
                sig = m.group(3).strip()
                role = _classify_cqrs_role(name, sig, [])
                side_effects = _detect_side_effects([name, sig])
                cur_funcs.append({
                    "name": name,
                    "role": role,
                    "docstring": sig,
                    "calls": [],
                    "side_effects": side_effects,
                    "is_async": name.startswith("~") or "async" in sig.lower(),
                    "line": lineno,
                })
    if cur_mod and cur_funcs and len(modules) < max_modules and total_funcs < max_functions:
        modules.append({"path": cur_mod, "functions": cur_funcs[:max_functions]})

    if not modules:
        return None
    return {
        "system": {"type": "code2schema", "version": "0.1", "source": "function.toon"},
        "modules": modules,
    }


def extract_from_map_toon(map_path: Path, max_modules: int = 32, max_functions: int = 128) -> dict[str, Any] | None:
    """Extract code intents from a code2llm map.toon.yaml file."""
    try:
        text = Path(map_path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    modules = []
    in_details = False
    cur_mod = None
    cur_funcs: list[dict[str, Any]] = []
    total_funcs = 0
    for line in text.splitlines():
        if line.strip() == "D:":
            in_details = True
            continue
        if not in_details:
            continue
        if line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(".py:"):
            if cur_mod and cur_funcs:
                modules.append({"path": cur_mod, "functions": cur_funcs[:max_functions]})
                total_funcs += len(cur_funcs)
                if len(modules) >= max_modules or total_funcs >= max_functions:
                    break
            cur_mod = line.strip().rstrip(":")
            cur_funcs = []
        elif cur_mod and line.startswith("    ") and "(" in line:
            stripped = line.strip()
            if stripped.startswith("e:"):
                continue
            name_part, _, sig = stripped.partition("(")
            name = name_part.strip().split(".")[-1].split(":")[0].strip()
            if not name or not name.isidentifier():
                continue
            role = _classify_cqrs_role(name, sig, [])
            side_effects = _detect_side_effects([name, sig])
            cur_funcs.append({
                "name": name,
                "role": role,
                "docstring": f"({sig}",
                "calls": [],
                "side_effects": side_effects,
                "is_async": name.startswith("~") or "async" in sig.lower(),
                "line": 1,
            })
    if cur_mod and cur_funcs and len(modules) < max_modules and total_funcs < max_functions:
        modules.append({"path": cur_mod, "functions": cur_funcs[:max_functions]})

    if not modules:
        return None
    return {
        "system": {"type": "code2schema", "version": "0.1", "source": "map.toon.yaml"},
        "modules": modules,
    }


def extract_project_code_intents(repo_root: Path, max_modules: int = 32, max_functions: int = 128) -> dict[str, Any] | None:
    """Extract code intents from a repository using code2schema or AST fallback.
    
    Returns a dict matching code2schema SchemaIR specification:
    {
      "system": {"type": "code2schema", "version": "0.1"},
      "modules": [...]
    }
    """
    repo_root = Path(repo_root)
    if not repo_root.exists():
        return None

    if repo_root.is_file():
        if repo_root.name.endswith(".toon") or repo_root.name == "function.toon":
            return extract_from_function_toon(repo_root, max_modules=max_modules, max_functions=max_functions)
        if repo_root.name.endswith(".toon.yaml") or repo_root.name == "map.toon.yaml":
            return extract_from_map_toon(repo_root, max_modules=max_modules, max_functions=max_functions)

    if repo_root.is_dir():
        func_toon = repo_root / "function.toon"
        if func_toon.is_file():
            res = extract_from_function_toon(func_toon, max_modules=max_modules, max_functions=max_functions)
            if res and res.get("modules"):
                return res
        map_toon = repo_root / "map.toon.yaml"
        if map_toon.is_file():
            res = extract_from_map_toon(map_toon, max_modules=max_modules, max_functions=max_functions)
            if res and res.get("modules"):
                return res

    py_files = _collect_py_files(repo_root, max_files=max_modules * 2)
    if not py_files:
        return None

    # 1. Try code2schema if available
    c2s = _try_import_code2schema()
    if c2s is not None:
        try:
            modules = []
            for fpath in py_files:
                mod = c2s.extract_module(fpath)
                if mod is not None:
                    modules.append(mod)
                if len(modules) >= max_modules:
                    break
            if modules:
                schema_ir = c2s.analyze(modules)
                data = schema_ir.model_dump()
                if isinstance(data, dict) and "system" in data and "modules" in data:
                    return data
        except Exception as e:
            logger.debug("code2schema extraction failed, falling back to AST: %s", e)

    # 2. Resilient AST fallback
    collected_modules = []
    total_funcs = 0
    for py_path in py_files:
        mod = _ast_extract_module(py_path)
        if mod and mod["functions"]:
            mod["functions"] = mod["functions"][:max_functions]
            collected_modules.append(mod)
            total_funcs += len(mod["functions"])
            if len(collected_modules) >= max_modules or total_funcs >= max_functions:
                break

    if not collected_modules:
        return None

    return {
        "system": {"type": "code2schema", "version": "0.1"},
        "modules": collected_modules,
    }
