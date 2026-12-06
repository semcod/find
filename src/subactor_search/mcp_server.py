"""Small, read-only MCP stdio adapter for the local search index.

The adapter deliberately exposes retrieval only. It never indexes, executes
project code, writes the SQLite database or treats model output as authority.
Each JSON-RPC message is one UTF-8 line so the server can be launched directly
by an MCP host as a child process.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO

from .search import (
    ask,
    format_similar_toon,
    format_toon as format_ask_toon,
    projects,
    similar_projects,
    status,
)
from .intent_search import (
    diagnose_pipeline_gap,
    find_toolchains,
    format_gap_toon,
    format_pipeline_plan,
    format_toolchain_mermaid,
    format_toolchain_toon,
    format_toon as format_intent_toon,
    search_intents,
    simulate_pipeline_execution,
    validate_pipeline_plan,
)
from .intent_query import intent_schema
from .intent_code import extract_project_code_intents, format_code_intents_toon
from .intent_adapters import adapt

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2024-11-05")
SERVER_NAME = "subactor-search"
SERVER_VERSION = "0.1.0"
MAX_MESSAGE_BYTES = 1_048_576

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "search_projects",
        "description": (
            "Search the bounded local project snapshot and return cited, "
            "extractive evidence. This tool is read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search DSL or Polish/English natural-language query.",
                    "minLength": 1,
                    "maxLength": 2000,
                },
                "mode": {"type": "string", "enum": ["auto", "dsl", "nl"]},
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of projects to return (1..50).",
                    "minimum": 1,
                    "maximum": 50,
                },
                "group_by_project": {
                    "type": "boolean",
                    "description": "Return at most one top hit per distinct project.",
                },
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_projects",
        "description": "List indexed projects matching a bounded glob pattern.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "default": "*", "maxLength": 200},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10000},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "similar_projects",
        "description": "Find repositories similar to a target project using weighted TF-IDF over profiles, docs, dependencies and intents. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "minLength": 1, "maxLength": 200},
                "org": {"type": "string", "default": "*", "maxLength": 200},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "index_status",
        "description": "Return private index size and the last bounded refresh summary.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
)
TOOLS += (
    {
        "name": "search_intents",
        "description": "Find typed declared capabilities with source hashes; PL/EN controlled vocabulary or capability DSL. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search DSL or Polish/English natural-language query.",
                    "minLength": 1,
                    "maxLength": 2000,
                },
                "mode": {"type": "string", "enum": ["auto", "dsl", "nl"]},
                "io": {
                    "type": "string",
                    "enum": ["declared", "inferred"],
                    "description": "Filter by strict declared I/O or allow inferred semantic I/O.",
                },
                "rerank": {
                    "type": "boolean",
                    "description": "Enable bounded LLM reranking for candidate ordering.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of capability matches to return (1..50).",
                    "minimum": 1,
                    "maximum": 50,
                },
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {"name": "intent_schema", "description": "Supported intent capabilities, filters and interpretation limits.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {
        "name": "find_toolchain",
        "description": "Find multi-step composition toolchains connecting an input type to an output type.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Starting input type (e.g. source-code, natural-language).", "minLength": 1, "maxLength": 100},
                "output": {"type": "string", "description": "Target output type (e.g. documentation, compatibility-report).", "minLength": 1, "maxLength": 100},
                "max_depth": {"type": "integer", "description": "Maximum steps in the chain (1..3, default 2).", "minimum": 1, "maximum": 3},
                "limit": {"type": "integer", "description": "Maximum number of toolchains to return (1..20, default 10).", "minimum": 1, "maximum": 20},
                "via": {"type": "string", "description": "Filter step by capability, project, or domain glob (e.g. dsl-* or *manifest*).", "maxLength": 100},
                "stage": {"type": "string", "enum": ["extract", "validate", "generate", "execute"], "description": "Require stage anywhere in the pipeline."},
                "max_effect": {"type": "string", "enum": ["pure", "read", "write", "controlled-effects", "system-effects"], "description": "Maximum allowed effect level."},
                "format": {"type": "string", "enum": ["json", "toon", "mermaid", "plan"]},
            },
            "required": ["input", "output"],
            "additionalProperties": False,
        },
    },
    {
        "name": "validate_pipeline_plan",
        "description": "Validate a pipeline execution plan for topology, cycle freedom, type continuity and effect bounds.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {
                    "type": "object",
                    "description": "Pipeline execution plan object matching schema subactor.pipeline/plan/v1.",
                },
            },
            "required": ["plan"],
            "additionalProperties": False,
        },
    },
    {
        "name": "simulate_pipeline_execution",
        "description": "Simulate pipeline DAG execution, computing topological batches, concurrency factor and artifact dataflow.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {
                    "type": "object",
                    "description": "Pipeline execution plan object matching schema subactor.pipeline/plan/v1.",
                },
            },
            "required": ["plan"],
            "additionalProperties": False,
        },
    },
    {
        "name": "diagnose_pipeline_gap",
        "description": "Diagnose missing capability links between an input and output type when no pipeline exists.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Starting input type.", "minLength": 1, "maxLength": 100},
                "output": {"type": "string", "description": "Target output type.", "minLength": 1, "maxLength": 100},
                "max_depth": {"type": "integer", "description": "Maximum steps explored (1..3, default 2).", "minimum": 1, "maximum": 3},
                "via": {"type": "string", "description": "Filter step by capability, project, or domain glob.", "maxLength": 100},
                "stage": {"type": "string", "enum": ["extract", "validate", "generate", "execute"], "description": "Require stage anywhere in the exploration."},
                "max_effect": {"type": "string", "enum": ["pure", "read", "write", "controlled-effects", "system-effects"], "description": "Maximum allowed effect level."},
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "required": ["input", "output"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_outdated_dependencies",
        "description": "Find outdated dependencies across projects in the local fleet (Python, Node.js, Rust).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Glob pattern for project (e.g. semcod/*)", "maxLength": 200},
                "ecosystem": {"type": "string", "enum": ["all", "pypi", "npm", "cargo"]},
                "type": {"type": "string", "enum": ["all", "major", "minor", "patch"]},
                "offline": {"type": "boolean", "description": "Use local cache only."},
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "extract_code_intents",
        "description": "Extract code intents (CQRS roles, capabilities, docstrings, side-effects) on the fly from a repository or Python file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Filesystem path to repository directory or Python source file.",
                    "minLength": 1,
                    "maxLength": 1000,
                },
                "role": {
                    "type": "string",
                    "enum": ["command", "query", "orchestrator"],
                    "description": "Filter extracted functions by CQRS role.",
                },
                "stage": {
                    "type": "string",
                    "enum": ["extract", "validate", "generate", "execute"],
                    "description": "Filter extracted functions by pipeline stage.",
                },
                "format": {"type": "string", "enum": ["json", "toon"]},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
)
TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)


def _error_response(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result_response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _select_protocol(requested: Any) -> str:
    if requested in PROTOCOL_VERSIONS:
        return requested
    return PROTOCOL_VERSIONS[0]


def _require_object(value: Any, code: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(code)
    return value


def _arguments(params: Any, allowed: frozenset[str]) -> dict[str, Any]:
    params = _require_object(params, "invalid_arguments")
    unknown = set(params) - allowed
    if unknown:
        raise ValueError("unknown_arguments:" + ",".join(sorted(unknown)))
    return params


def _call_tool(name: Any, arguments: Any, db_path: Path) -> dict[str, Any]:
    if not isinstance(name, str) or name not in TOOL_NAMES:
        raise LookupError("tool_not_found")

    if name in {"search_projects", "search_intents"}:
        allowed = (
            frozenset({"query", "mode", "format", "io", "rerank", "limit"})
            if name == "search_intents"
            else frozenset({"query", "mode", "format", "limit", "group_by_project"})
        )
        args = _arguments(arguments, allowed)
        query = args.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ValueError("query_must_be_1_to_2000_characters")
        mode = args.get("mode", "auto")
        if mode not in {"auto", "dsl", "nl"}:
            raise ValueError("mode_must_be_auto_dsl_or_nl")
        fmt = args.get("format", "json")
        if fmt not in {"json", "toon"}:
            raise ValueError("format_must_be_json_or_toon")
        limit_param = args.get("limit")
        if limit_param is not None:
            if isinstance(limit_param, bool) or not isinstance(limit_param, int) or not 1 <= limit_param <= 50:
                raise ValueError("limit_must_be_1_to_50")
        if name == "search_intents":
            io_param = args.get("io")
            if io_param is not None and io_param not in {"declared", "inferred"}:
                raise ValueError("io_must_be_declared_or_inferred")
            rerank_param = args.get("rerank")
            if rerank_param is not None and not isinstance(rerank_param, bool):
                raise ValueError("rerank_must_be_boolean")
            return search_intents(db_path, query, mode, io=io_param, rerank=rerank_param, limit=limit_param)
        group_param = args.get("group_by_project", False)
        if not isinstance(group_param, bool):
            raise ValueError("group_by_project_must_be_boolean")
        return ask(db_path, query, mode, limit=limit_param, group_by_project=group_param)

    if name == "similar_projects":
        args = _arguments(arguments, frozenset({"project", "org", "limit", "format"}))
        target_proj = args.get("project")
        if not isinstance(target_proj, str) or not target_proj.strip() or len(target_proj) > 200:
            raise ValueError("project_must_be_1_to_200_characters")
        org_param = args.get("org", "*")
        if not isinstance(org_param, str) or not org_param.strip() or len(org_param) > 200:
            raise ValueError("org_must_be_1_to_200_characters")
        limit_param = args.get("limit", 10)
        if isinstance(limit_param, bool) or not isinstance(limit_param, int) or not 1 <= limit_param <= 50:
            raise ValueError("limit_must_be_1_to_50")
        fmt = args.get("format", "json")
        if fmt not in {"json", "toon"}:
            raise ValueError("format_must_be_json_or_toon")
        return similar_projects(db_path, target_proj, limit=limit_param, org=org_param)

    if name == "list_projects":
        args = _arguments(arguments, frozenset({"pattern", "limit"}))
        pattern = args.get("pattern", "*")
        if not isinstance(pattern, str) or not pattern or len(pattern) > 200:
            raise ValueError("pattern_must_be_1_to_200_characters")
        limit = args.get("limit", 100)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ValueError("limit_must_be_1_to_10000")
        return {"projects": projects(db_path, pattern, limit)}

    if name == "find_toolchain":
        args = _arguments(arguments, frozenset({"input", "output", "max_depth", "limit", "format", "via", "stage", "max_effect"}))
        inp = args.get("input")
        out = args.get("output")
        if not isinstance(inp, str) or not inp.strip() or len(inp) > 100:
            raise ValueError("input_must_be_1_to_100_characters")
        if not isinstance(out, str) or not out.strip() or len(out) > 100:
            raise ValueError("output_must_be_1_to_100_characters")
        max_depth = args.get("max_depth", 2)
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 3:
            raise ValueError("max_depth_must_be_1_to_3")
        limit = args.get("limit", 10)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError("limit_must_be_1_to_20")
        via = args.get("via")
        if via is not None:
            if not isinstance(via, str) or not via.strip() or len(via) > 100:
                raise ValueError("via_must_be_1_to_100_characters")
            via = via.strip()
        stage = args.get("stage")
        if stage is not None and stage not in {"extract", "validate", "generate", "execute"}:
            raise ValueError("stage_must_be_extract_validate_generate_or_execute")
        max_effect = args.get("max_effect")
        if max_effect is not None and max_effect not in {"pure", "read", "write", "controlled-effects", "system-effects"}:
            raise ValueError("invalid_max_effect")
        fmt = args.get("format", "json")
        if fmt not in {"json", "toon", "mermaid", "plan"}:
            raise ValueError("format_must_be_json_toon_mermaid_or_plan")
        result = find_toolchains(db_path, inp, out, max_depth, limit, via=via, stage=stage, max_effect=max_effect)
        if fmt == "plan":
            return format_pipeline_plan(result)
        return result

    if name == "validate_pipeline_plan":
        args = _arguments(arguments, frozenset({"plan"}))
        plan = args.get("plan")
        if not isinstance(plan, dict):
            raise ValueError("plan_must_be_an_object")
        return validate_pipeline_plan(plan)

    if name == "simulate_pipeline_execution":
        args = _arguments(arguments, frozenset({"plan"}))
        plan = args.get("plan")
        if not isinstance(plan, dict):
            raise ValueError("plan_must_be_an_object")
        return simulate_pipeline_execution(plan)

    if name == "diagnose_pipeline_gap":
        args = _arguments(arguments, frozenset({"input", "output", "max_depth", "format", "via", "stage", "max_effect"}))
        inp = args.get("input")
        out = args.get("output")
        if not isinstance(inp, str) or not inp.strip() or len(inp) > 100:
            raise ValueError("input_must_be_1_to_100_characters")
        if not isinstance(out, str) or not out.strip() or len(out) > 100:
            raise ValueError("output_must_be_1_to_100_characters")
        max_depth = args.get("max_depth", 2)
        if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 3:
            raise ValueError("max_depth_must_be_1_to_3")
        via = args.get("via")
        if via is not None:
            if not isinstance(via, str) or not via.strip() or len(via) > 100:
                raise ValueError("via_must_be_1_to_100_characters")
            via = via.strip()
        stage = args.get("stage")
        if stage is not None and stage not in {"extract", "validate", "generate", "execute"}:
            raise ValueError("stage_must_be_extract_validate_generate_or_execute")
        max_effect = args.get("max_effect")
        if max_effect is not None and max_effect not in {"pure", "read", "write", "controlled-effects", "system-effects"}:
            raise ValueError("invalid_max_effect")
        fmt = args.get("format", "json")
        if fmt not in {"json", "toon"}:
            raise ValueError("format_must_be_json_or_toon")
        return diagnose_pipeline_gap(db_path, inp, out, max_depth, via=via, stage=stage, max_effect=max_effect)

    if name == "check_outdated_dependencies":
        from .outdated import scan_outdated_dependencies
        args = _arguments(arguments, frozenset({"project", "ecosystem", "type", "offline", "format"}))
        root = Path.home() / "github"
        if not root.is_dir():
            root = db_path.parent
        return scan_outdated_dependencies(
            root=root,
            project_pattern=args.get("project", "*"),
            ecosystem=args.get("ecosystem", "all"),
            bump_type_filter=args.get("type", "all"),
            offline=args.get("offline", True),
        )

    if name == "extract_code_intents":
        args = _arguments(arguments, frozenset({"path", "format", "role", "stage"}))
        p_str = args.get("path")
        if not isinstance(p_str, str) or not p_str.strip() or len(p_str) > 1000:
            raise ValueError("path_must_be_1_to_1000_characters")
        fmt = args.get("format", "json")
        if fmt not in {"json", "toon"}:
            raise ValueError("format_must_be_json_or_toon")
        role = args.get("role")
        if role is not None and role not in {"command", "query", "orchestrator"}:
            raise ValueError("role_must_be_command_query_or_orchestrator")
        stage = args.get("stage")
        if stage is not None and stage not in {"extract", "validate", "generate", "execute"}:
            raise ValueError("stage_must_be_extract_validate_generate_or_execute")
        target_path = Path(p_str.strip())
        if not target_path.exists():
            raise ValueError("path_does_not_exist")
        schema = extract_project_code_intents(target_path)
        if not schema:
            raise ValueError("no_python_modules_found")
        doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "live"}
        records, _, _ = adapt(doc)
        if role or stage:
            from .intent_code import filter_code_intents
            records = filter_code_intents(records, role=role, stage=stage)
        return {
            "schema": "subactor.search/code-intents/v1",
            "path": str(target_path),
            "role_filter": role,
            "stage_filter": stage,
            "modules_count": len(schema.get("modules", [])),
            "records_count": len(records),
            "records": records,
        }

    _arguments(arguments, frozenset())
    return intent_schema() if name == "intent_schema" else status(db_path)


def _tool_response(name: Any, arguments: Any, db_path: Path) -> dict[str, Any]:
    try:
        payload = _call_tool(name, arguments, db_path)
    except LookupError:
        raise
    except ValueError as exc:
        payload = {"error": "invalid_tool_arguments", "message": str(exc)}
        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "structuredContent": payload,
            "isError": True,
        }
    except Exception:
        payload = {"error": "search_unavailable"}
        return {
            "content": [{"type": "text", "text": json.dumps(payload)}],
            "structuredContent": payload,
            "isError": True,
        }
    fmt = arguments.get("format", "json") if isinstance(arguments, dict) else "json"
    if fmt == "toon" and name in {"search_projects", "search_intents", "find_toolchain", "diagnose_pipeline_gap", "check_outdated_dependencies", "extract_code_intents", "similar_projects"}:
        if name == "find_toolchain":
            text_content = format_toolchain_toon(payload)
        elif name == "diagnose_pipeline_gap":
            text_content = format_gap_toon(payload)
        elif name == "search_intents":
            text_content = format_intent_toon(payload)
        elif name == "check_outdated_dependencies":
            from .outdated import format_outdated_toon
            text_content = format_outdated_toon(payload)
        elif name == "extract_code_intents":
            text_content = format_code_intents_toon(payload)
        elif name == "similar_projects":
            text_content = format_similar_toon(payload)
        else:
            text_content = format_ask_toon(payload)
    elif fmt == "mermaid" and name == "find_toolchain":
        text_content = format_toolchain_mermaid(payload)
    else:
        text_content = json.dumps(payload, ensure_ascii=False)
    return {
        "content": [{"type": "text", "text": text_content}],
        "structuredContent": payload,
    }


def handle_message(message: Any, db_path: Path) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message; return None for notifications."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error_response(None, -32600, "invalid_request")
    method = message.get("method")
    request_id = message.get("id")
    if not isinstance(method, str):
        return _error_response(request_id, -32600, "method_required")
    if "id" not in message:
        return None

    params = message.get("params", {})
    if method == "initialize":
        try:
            params = _require_object(params, "invalid_initialize_params")
        except ValueError as exc:
            return _error_response(request_id, -32602, str(exc))
        return _result_response(
            request_id,
            {
                "protocolVersion": _select_protocol(params.get("protocolVersion")),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": "Read-only cited search over the local indexed project snapshot.",
            },
        )
    if method == "ping":
        return _result_response(request_id, {})
    if method == "tools/list":
        return _result_response(request_id, {"tools": list(TOOLS)})
    if method == "tools/call":
        try:
            params = _require_object(params, "invalid_tool_call_params")
            result = _tool_response(params.get("name"), params.get("arguments", {}), db_path)
        except LookupError as exc:
            return _error_response(request_id, -32602, str(exc))
        except ValueError as exc:
            return _error_response(request_id, -32602, str(exc))
        return _result_response(request_id, result)
    return _error_response(request_id, -32601, "method_not_found")


def _write_message(output: BinaryIO, message: dict[str, Any]) -> None:
    encoded = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    output.write(encoded + b"\n")
    output.flush()


def run_stdio(
    db_path: Path,
    input_stream: BinaryIO | None = None,
    output_stream: BinaryIO | None = None,
) -> int:
    """Run the newline-delimited MCP stdio transport until stdin closes."""
    input_stream = sys.stdin.buffer if input_stream is None else input_stream
    output_stream = sys.stdout.buffer if output_stream is None else output_stream
    for raw_line in input_stream:
        if len(raw_line) > MAX_MESSAGE_BYTES:
            _write_message(output_stream, _error_response(None, -32600, "message_too_large"))
            continue
        try:
            message = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _write_message(output_stream, _error_response(None, -32700, "parse_error"))
            continue
        messages = message if isinstance(message, list) else [message]
        if not messages:
            messages = [None]
        for item in messages:
            response = handle_message(item, Path(db_path))
            if response is not None:
                _write_message(output_stream, response)
    return 0
