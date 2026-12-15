"""CLI plus a loopback-only, read-only HTTP interface."""

import argparse
from importlib.metadata import PackageNotFoundError, version as _pkg_version
import json
import logging
import statistics
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger(__name__)

from .intent_index import index_intents
from .intent_query import intent_schema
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
from .indexer import index_fleet
from .mcp_server import run_stdio
from .outdated import (
    format_outdated_console,
    format_outdated_toon,
    scan_outdated_dependencies,
)
from .search import (
    ask,
    format_similar_toon,
    format_toon as format_ask_toon,
    projects,
    similar_projects,
    status,
)
from .storage import default_db


def make_server(db_path, host="127.0.0.1", port=8766):
    if host != "127.0.0.1":
        raise ValueError("HTTP v1 obsługuje wyłącznie 127.0.0.1.")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Queries may contain private source terms.

        def do_GET(self):
            if len(self.path) > 8192:
                self.reply(414, {"error": "request_too_long"})
                return
            # Reject browser-origin requests and nonlocal Host (DNS rebinding).
            host_header = self.headers.get("Host", "")
            if host_header.split(":")[0] not in {"127.0.0.1", "localhost"} or self.headers.get("Origin"):
                self.reply(403, {"error": "local_clients_only"})
                return
            url = urlsplit(self.path)
            try:
                values = parse_qs(url.query, max_num_fields=10)
                get = lambda key, default="": values.get(key, [default])[0]
                fmt = get("format", "json")
                if fmt not in {"json", "toon", "mermaid", "plan"}:
                    raise ValueError("format = json|toon|mermaid|plan")
                if url.path == "/health":
                    result = status(db_path)
                elif url.path == "/search":
                    limit_val = get("limit")
                    limit = int(limit_val) if limit_val.isdigit() else None
                    group_val = get("group") or get("by_project")
                    group_by_project = group_val.lower() in {"project", "true", "1", "yes"}
                    result = ask(db_path, get("q"), get("mode", "auto"), limit=limit, group_by_project=group_by_project)
                    if fmt == "toon":
                        self.reply(200, format_ask_toon(result), content_type="text/plain; charset=utf-8")
                        return
                elif url.path == "/similar":
                    target = get("project") or get("p") or get("target")
                    if not target:
                        raise ValueError("Wymagany parametr: project")
                    org_val = get("org", "*") or "*"
                    limit_val = get("limit")
                    limit = int(limit_val) if limit_val.isdigit() else 10
                    result = similar_projects(db_path, target, limit=limit, org=org_val)
                    if fmt == "toon":
                        self.reply(200, format_similar_toon(result), content_type="text/plain; charset=utf-8")
                        return
                elif url.path == "/intent":
                    q = get("query") or get("q")
                    if not q:
                        raise ValueError("Wymagany parametr: query lub q")
                    rerank_val = get("rerank")
                    rerank = rerank_val.lower() in {"true", "1", "llm", "yes"} if rerank_val else None
                    limit_val = get("limit")
                    limit = int(limit_val) if limit_val.isdigit() else None
                    result = search_intents(db_path, q, get("mode", "auto"), io=get("io"), rerank=rerank, limit=limit)
                    if fmt == "toon":
                        self.reply(200, format_intent_toon(result), content_type="text/plain; charset=utf-8")
                        return
                elif url.path == "/intent/schema":
                    result = intent_schema()
                elif url.path == "/intent/extract":
                    p_str = get("path") or get("p")
                    if not p_str:
                        raise ValueError("Wymagany parametr: path lub p")
                    target_path = Path(p_str)
                    if not target_path.exists():
                        raise ValueError(f"Ścieżka nie istnieje: {p_str}")
                    role_filter = get("role") or None
                    stage_filter = get("stage") or None
                    from .intent_code import extract_project_code_intents, format_code_intents_toon, filter_code_intents
                    from .intent_adapters import adapt
                    schema = extract_project_code_intents(target_path)
                    if not schema:
                        raise ValueError(f"Nie znaleziono modułów Pythona w {p_str}")
                    doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "live"}
                    records, quality, gaps = adapt(doc)
                    if role_filter or stage_filter:
                        records = filter_code_intents(records, role=role_filter, stage=stage_filter)
                    result = {
                        "schema": "subactor.search/code-intents/v1",
                        "path": str(target_path),
                        "role_filter": role_filter,
                        "stage_filter": stage_filter,
                        "modules_count": len(schema.get("modules", [])),
                        "records_count": len(records),
                        "records": records,
                    }
                    if fmt == "toon":
                        self.reply(200, format_code_intents_toon(result), content_type="text/plain; charset=utf-8")
                        return
                elif url.path == "/toolchain":
                    inp = get("input") or get("in")
                    out = get("output") or get("out")
                    if not inp or not out:
                        raise ValueError("Wymagane parametry: input i output")
                    max_depth = int(get("max_depth", "2"))
                    limit = int(get("limit", "10"))
                    via = get("via") or None
                    stage = get("stage") or None
                    max_effect = get("max_effect") or None
                    result = find_toolchains(db_path, inp, out, max_depth, limit, via=via, stage=stage, max_effect=max_effect)
                    if fmt == "toon":
                        self.reply(200, format_toolchain_toon(result), content_type="text/plain; charset=utf-8")
                        return
                    if fmt == "mermaid":
                        self.reply(200, format_toolchain_mermaid(result), content_type="text/vnd.mermaid; charset=utf-8")
                        return
                    if fmt == "plan":
                        self.reply(200, format_pipeline_plan(result))
                        return
                elif url.path == "/pipeline/validate":
                    inp = get("input") or get("in")
                    out = get("output") or get("out")
                    if not inp or not out:
                        raise ValueError("Wymagane parametry: input i output")
                    tc_res = find_toolchains(db_path, inp, out, limit=1)
                    plan = format_pipeline_plan(tc_res)
                    result = validate_pipeline_plan(plan)
                elif url.path == "/pipeline/simulate":
                    inp = get("input") or get("in")
                    out = get("output") or get("out")
                    if not inp or not out:
                        raise ValueError("Wymagane parametry: input i output")
                    max_depth = int(get("max_depth", "2"))
                    via = get("via") or None
                    stage = get("stage") or None
                    max_effect = get("max_effect") or None
                    tc_res = find_toolchains(db_path, inp, out, max_depth, limit=1, via=via, stage=stage, max_effect=max_effect)
                    plan = format_pipeline_plan(tc_res)
                    result = simulate_pipeline_execution(plan)
                elif url.path == "/pipeline/diagnose":
                    inp = get("input") or get("in")
                    out = get("output") or get("out")
                    if not inp or not out:
                        raise ValueError("Wymagane parametry: input i output")
                    max_depth = int(get("max_depth", "2"))
                    via = get("via") or None
                    stage = get("stage") or None
                    max_effect = get("max_effect") or None
                    result = diagnose_pipeline_gap(db_path, inp, out, max_depth, via=via, stage=stage, max_effect=max_effect)
                    if fmt == "toon":
                        self.reply(200, format_gap_toon(result), content_type="text/plain; charset=utf-8")
                        return
                elif url.path == "/projects":
                    result = projects(db_path, get("pattern", "*"), int(get("limit", "100")))
                elif url.path == "/outdated":
                    result = scan_outdated_dependencies(
                        root=Path(get("root", str(Path.home() / "github"))),
                        project_pattern=get("project", "*"),
                        ecosystem=get("ecosystem", "all"),
                        bump_type_filter=get("type", "all"),
                        offline=get("offline", "false").lower() in ("true", "1", "yes"),
                    )
                    if fmt == "toon":
                        self.reply(200, format_outdated_toon(result), content_type="text/plain; charset=utf-8")
                        return
                else:
                    self.reply(404, {"error": "not_found"})
                    return
                self.reply(200, result)
            except ValueError as exc:
                self.reply(400, {"error": str(exc)})
            except Exception:
                self.reply(500, {"error": "search_unavailable"})

        def do_POST(self):
            if len(self.path) > 8192:
                self.reply(414, {"error": "request_too_long"})
                return
            host_header = self.headers.get("Host", "")
            if host_header.split(":")[0] not in {"127.0.0.1", "localhost"} or self.headers.get("Origin"):
                self.reply(403, {"error": "local_clients_only"})
                return
            url = urlsplit(self.path)
            try:
                if url.path in {"/pipeline/validate", "/pipeline/simulate"}:
                    length = int(self.headers.get("Content-Length", 0))
                    if length <= 0 or length > 1_048_576:
                        raise ValueError("Nieprawidłowy Content-Length (1..1MB)")
                    raw = self.rfile.read(length).decode("utf-8")
                    plan = json.loads(raw)
                    if url.path == "/pipeline/validate":
                        result = validate_pipeline_plan(plan)
                    else:
                        result = simulate_pipeline_execution(plan)
                    self.reply(200, result)
                else:
                    self.reply(404, {"error": "not_found"})
            except ValueError as exc:
                self.reply(400, {"error": str(exc)})
            except Exception:
                self.reply(500, {"error": "validation_unavailable"})

        def reply(self, code, value, content_type="application/json; charset=utf-8"):
            if isinstance(value, str):
                raw = value.encode("utf-8")
            else:
                raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

    return ThreadingHTTPServer((host, port), Handler)


def benchmark(db_path, rounds=5):
    if not 1 <= rounds <= 100:
        raise ValueError("rounds = 1..100")
    records = projects(db_path, limit=10000)
    if not records:
        raise ValueError("Indeks nie zawiera projektów.")
    # Probe distributed projects as well as fleet-wide text, on the existing index.
    sample = records[::max(1, len(records) // 5)][:5]
    queries = ["project:" + p["id"] for p in sample] + [
        "text:sqlite limit:5", "topic:tests limit:5",
        "Jak uruchomić " + sample[0]["id"] + "?"]
    durations, outcomes = [], []
    for _ in range(rounds):
        for query in queries:
            start = time.perf_counter()
            result = ask(db_path, query)
            elapsed = (time.perf_counter() - start) * 1000
            durations.append(elapsed)
            outcomes.append({"query": query, "ms": round(elapsed, 3),
                             "status": result["status"], "hits": len(result["evidence"])})
    ordered = sorted(durations)
    return {"schema": "subactor.search/benchmark/v1", "projects": len(records),
            "queries": len(durations), "budget_ms": 15000,
            "p50_ms": round(statistics.median(durations), 3),
            "p95_ms": round(ordered[max(0, int(len(ordered) * 0.95) - 1)], 3),
            "max_ms": round(max(durations), 3), "within_budget": max(durations) < 15000,
            "method": "sequential library calls, connection per query; existing index; includes retrieval and formatting",
            "samples": outcomes}


def _resolve_version() -> str:
    from .autoupdate import _search_distribution_name

    try:
        return _pkg_version(_search_distribution_name())
    except PackageNotFoundError:
        version_file = Path(__file__).resolve().parents[2] / "VERSION"
        if version_file.is_file():
            return version_file.read_text(encoding="utf-8").strip()
        return "0.1.0"


def main(argv=None, *, prog="subactor-search"):
    try:
        from .autoupdate import check_for_updates
        check_for_updates()
    except Exception:
        pass

    parser = argparse.ArgumentParser(prog=prog)
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {_resolve_version()}")
    parser.add_argument("--db", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index", help="Build/refresh the local fleet snapshot")
    index.add_argument("--root", type=Path, default=Path.home() / "github")
    index.add_argument("--org", action="append", default=[])
    index.add_argument("--max-files", type=int, default=80)
    index.add_argument("--max-bytes", type=int, default=524288)
    index.add_argument("--workers", type=int, default=4)
    index.add_argument("--skip-intents", action="store_true", help="Skip refreshing capability intent projections")
    search = commands.add_parser("ask", help="Query in DSL or Polish/English NL")
    search.add_argument("query")
    search.add_argument("--mode", choices=["auto", "dsl", "nl"], default="auto")
    search.add_argument("--limit", type=int, default=None, help="Max results (1..50)")
    search.add_argument("--by-project", action="store_true", help="Return at most one best hit per distinct project")
    search.add_argument("--json", action="store_true")
    search.add_argument("--toon", action="store_true", help="Output in compact Token-Oriented Object Notation (TOON)")
    sim_cmd = commands.add_parser("similar", help="Find repositories similar to a target project")
    sim_cmd.add_argument("project", help="Target project (owner/repo, alias or remote origin)")
    sim_cmd.add_argument("--org", default="*", help="Filter candidates by organization (default: *)")
    sim_cmd.add_argument("--limit", type=int, default=10, help="Max results (1..50)")
    sim_cmd.add_argument("--json", action="store_true")
    sim_cmd.add_argument("--toon", action="store_true", help="Output in compact Token-Oriented Object Notation (TOON)")
    intent_index = commands.add_parser("index-intents", help="Refresh bounded capability projections")
    intent_index.add_argument("--root", type=Path, default=Path.home() / "github")
    intent_index.add_argument("--org", action="append", default=[])
    intent_index.add_argument("--workers", type=int, default=4)
    intent = commands.add_parser("intent", help="Retrieve declared capabilities using PL/EN NL or typed DSL")
    intent.add_argument("query")
    intent.add_argument("--mode", choices=["auto", "dsl", "nl"], default="auto")
    intent.add_argument("--io", choices=["declared", "inferred"], help="Filter by declared-only or allow inferred I/O")
    intent.add_argument("--rerank", action="store_true", help="Enable bounded LLM reranking for candidate ordering")
    intent.add_argument("--model", default=None, help="Model checkpoint for decision reranking (e.g. d1:2b)")
    intent.add_argument("--reranker", choices=["none", "d1", "d1:2b", "d1:3b", "liquid", "system-one"], default=None, help="Reranker backend")
    intent.add_argument("--limit", type=int, default=None, help="Max results (1..50)")
    intent.add_argument("--json", action="store_true")
    intent.add_argument("--toon", action="store_true", help="Output in compact Token-Oriented Object Notation (TOON)")
    commands.add_parser("intent-schema", help="Show supported concepts, filters and interpretation limits")
    tc_cmd = commands.add_parser("toolchain", help="Find multi-step composition toolchains connecting input to output")
    tc_cmd.add_argument("--input", "-i", required=True, help="Input type (e.g. source-code)")
    tc_cmd.add_argument("--output", "-o", required=True, help="Target output type (e.g. documentation)")
    tc_cmd.add_argument("--max-depth", type=int, default=2, choices=[1, 2, 3], help="Max steps (default: 2)")
    tc_cmd.add_argument("--limit", type=int, default=10, help="Max results (default: 10)")
    tc_cmd.add_argument("--via", help="Filter by capability, project, or domain glob (e.g. dsl-* or *manifest*)")
    tc_cmd.add_argument("--stage", choices=["extract", "validate", "generate", "execute"], help="Require stage in pipeline")
    tc_cmd.add_argument("--max-effect", choices=["pure", "read", "write", "controlled-effects", "system-effects"], help="Maximum allowed effect level")
    tc_cmd.add_argument("--json", action="store_true")
    tc_cmd.add_argument("--toon", action="store_true", help="Output in compact Token-Oriented Object Notation (TOON)")
    tc_cmd.add_argument("--mermaid", action="store_true", help="Output in Mermaid flowchart LR diagram format")
    tc_cmd.add_argument("--plan", action="store_true", help="Export as structured pipeline execution plan JSON")
    tc_cmd.add_argument("--validate", action="store_true", help="Validate the exported execution plan")
    tc_cmd.add_argument("--simulate", action="store_true", help="Simulate pipeline DAG execution and parallel batches")
    tc_cmd.add_argument("--diagnose", action="store_true", help="Diagnose pipeline capability and type gaps")
    diag_cmd = commands.add_parser("diagnose-gap", help="Diagnose capability and type gaps between input and output")
    diag_cmd.add_argument("--input", "-i", required=True, help="Starting input type")
    diag_cmd.add_argument("--output", "-o", required=True, help="Target output type")
    diag_cmd.add_argument("--max-depth", type=int, default=2, choices=[1, 2, 3], help="Max search depth (default: 2)")
    diag_cmd.add_argument("--via", help="Filter by capability, project, or domain glob")
    diag_cmd.add_argument("--stage", choices=["extract", "validate", "generate", "execute"], help="Require stage in pipeline")
    diag_cmd.add_argument("--max-effect", choices=["pure", "read", "write", "controlled-effects", "system-effects"], help="Maximum allowed effect level")
    diag_cmd.add_argument("--json", action="store_true")
    diag_cmd.add_argument("--toon", action="store_true", help="Output in compact Token-Oriented Object Notation (TOON)")
    val_plan = commands.add_parser("validate-plan", help="Validate a pipeline plan JSON for cycle freedom, type continuity and effects")
    val_plan.add_argument("file", nargs="?", default="-", help="Path to plan JSON file or - for stdin (default: -)")
    sim_plan = commands.add_parser("simulate-plan", help="Simulate pipeline DAG execution order, concurrency batches and dataflow")
    sim_plan.add_argument("file", nargs="?", default="-", help="Path to plan JSON file or - for stdin (default: -)")
    listing = commands.add_parser("projects", help="Machine-readable project map")
    listing.add_argument("--pattern", default="*")
    listing.add_argument("--limit", type=int, default=10000)
    commands.add_parser("status")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--rounds", type=int, default=5)
    outdated_cmd = commands.add_parser("outdated", help="Find outdated dependencies across projects in fleet")
    outdated_cmd.add_argument("--root", type=Path, default=Path.home() / "github")
    outdated_cmd.add_argument("--project", default="*")
    outdated_cmd.add_argument("--org", action="append", default=[])
    outdated_cmd.add_argument("--ecosystem", choices=["all", "pypi", "npm", "cargo"], default="all")
    outdated_cmd.add_argument("--type", choices=["all", "major", "minor", "patch"], default="all")
    outdated_cmd.add_argument("--workers", type=int, default=8)
    outdated_cmd.add_argument("--offline", action="store_true", help="Use local cache only without network requests")
    outdated_cmd.add_argument("--summary", action="store_true", help="Show summary statistics only")
    outdated_cmd.add_argument("--json", action="store_true")
    outdated_cmd.add_argument("--toon", action="store_true")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8766, help="Port HTTP (domyślnie: 8766)")
    extract_cmd = commands.add_parser("extract-intent", help="Extract code intents on the fly using autogrammar/code2schema or AST")
    extract_cmd.add_argument("path", type=Path, help="Path to repository or Python source tree")
    extract_cmd.add_argument("--role", choices=["command", "query", "orchestrator"], help="Filter by CQRS role")
    extract_cmd.add_argument("--stage", choices=["extract", "validate", "generate", "execute"], help="Filter by pipeline stage")
    extract_cmd.add_argument("--query", "-q", help="Optional intent query to score and rank extracted functions")
    extract_cmd.add_argument("--rerank", action="store_true", help="Rerank extracted functions using Liquid D1 decision adapter")
    extract_cmd.add_argument("--model", default="d1:2b", help="Model name for decision reranking (default: d1:2b)")
    extract_cmd.add_argument("--json", action="store_true")
    extract_cmd.add_argument("--toon", action="store_true")
    commands.add_parser("mcp", help="Run the read-only MCP stdio server")
    args = parser.parse_args(argv)
    if args.db is None:
        args.db = default_db(write=args.command in {"index", "index-intents"})
    try:
        if args.command == "index":
            def progress(project, count):
                if count % 25 == 0:
                    print(f"Indexed {count}: {project}", file=sys.stderr, flush=True)
            result = index_fleet(args.db, args.root, args.org, args.max_files, args.max_bytes,
                                 args.workers, progress)
            if not args.skip_intents:
                result["intents"] = index_intents(args.db, args.root, args.org, args.workers)
        elif args.command == "ask":
            result = ask(args.db, args.query, args.mode, limit=args.limit, group_by_project=args.by_project)
            if args.toon:
                print(format_ask_toon(result))
                return 0
            if not args.json:
                print(result["answer"])
                print(f'\nDSL: {result["dsl"]}\nCzas: {result["elapsed_ms"]} ms')
                print("Źródło: snapshot indeksu; aktualność i pokrycie dostępne z --json.")
                return 0
        elif args.command == "similar":
            result = similar_projects(args.db, args.project, limit=args.limit, org=args.org)
            if args.toon:
                print(format_similar_toon(result))
                return 0
            if not args.json:
                print(f"Podobne do {result['target']['project']} ({result['count']}, {result['elapsed_ms']} ms):")
                for i, item in enumerate(result["results"], 1):
                    extras = []
                    if item["shared_capabilities"]:
                        extras.append("caps: " + ",".join(item["shared_capabilities"]))
                    if item["shared_dependencies"]:
                        extras.append("deps: " + ",".join(item["shared_dependencies"][:4]))
                    if item["shared_terms"]:
                        extras.append("terms: " + ",".join(item["shared_terms"][:5]))
                    suffix = f" [{' | '.join(extras)}]" if extras else ""
                    print(f"  {i}. {item['project']} ({item['score']:.4f}){suffix}")
                return 0
        elif args.command == "index-intents":
            result = index_intents(args.db, args.root, args.org, args.workers)
        elif args.command == "intent-schema":
            result = intent_schema()
        elif args.command == "intent":
            rerank_fn = None
            req_model = getattr(args, "model", None)
            if getattr(args, "reranker", None) in ("d1", "d1:2b", "d1:3b", "liquid", "system-one"):
                from .decision_adapter import d1_reranker
                rerank_fn = d1_reranker
                req_model = req_model or ("d1:3b" if args.reranker == "d1:3b" else "d1:2b")
            result = search_intents(args.db, args.query, args.mode, io=args.io, rerank=args.rerank, rerank_fn=rerank_fn, limit=args.limit, **({"model": req_model} if req_model else {}))
            if args.toon:
                print(format_intent_toon(result))
                return 0
            if not args.json:
                print(f'DSL: {result["dsl"]}\nCzas: {result["elapsed_ms"]} ms')
                cov = result.get("query_coverage", {})
                if cov:
                    print(f'Pokrycie: {cov.get("total_hits")} wyników (deklarowane: {cov.get("declared_io_hits")}, inferowane: {cov.get("inferred_io_hits")})')
                rerank_meta = result.get("retrieval", {}).get("rerank")
                if rerank_meta and rerank_meta.get("enabled"):
                    print(f'Reranking: status={rerank_meta.get("status")}, model={rerank_meta.get("model")}, cached={rerank_meta.get("cached")}')
                for hit in result["results"]:
                    ev = hit["match"]["evidence"]
                    expl = hit.get("match_explanation", {})
                    print(f'{hit["project"]}: {hit["match"]["description"]}')
                    if hit.get("rerank_score") is not None:
                        src_str = f" (źródła: {', '.join(hit.get('candidate_sources', []))})" if hit.get("candidate_sources") else ""
                        reason_str = f" - {hit.get('rerank_reason')}" if hit.get("rerank_reason") else ""
                        print(f'  Ranking LLM: {hit["rerank_score"]:.3f}{src_str}{reason_str}')
                    elif hit.get("hybrid_score") is not None:
                        src_str = f" (źródła: {', '.join(hit.get('candidate_sources', []))})" if hit.get("candidate_sources") else ""
                        print(f'  Wynik hybrydowy: {hit["hybrid_score"]:.3f}{src_str}')
                    if expl.get("summary"):
                        print(f'  Dopasowanie: {expl["summary"]}')
                    print(f'  {ev["uri"]} sha256:{ev["sha256"]}')
                print("Snapshot deklaracji i raportów; działanie projektu nie zostało zweryfikowane.")
                return 0
        elif args.command == "toolchain":
            result = find_toolchains(
                args.db, args.input, args.output, args.max_depth, args.limit,
                via=args.via, stage=args.stage, max_effect=args.max_effect,
            )
            if args.validate:
                plan = format_pipeline_plan(result)
                val_res = validate_pipeline_plan(plan)
                print(json.dumps(val_res, ensure_ascii=False, indent=2))
                return 0 if val_res["valid"] else 1
            if args.simulate:
                plan = format_pipeline_plan(result)
                sim_res = simulate_pipeline_execution(plan)
                print(json.dumps(sim_res, ensure_ascii=False, indent=2))
                return 0 if sim_res["success"] else 1
            if args.diagnose:
                diag_res = diagnose_pipeline_gap(
                    args.db, args.input, args.output, args.max_depth,
                    via=args.via, stage=args.stage, max_effect=args.max_effect,
                )
                if args.toon:
                    print(format_gap_toon(diag_res))
                    return 0
                print(json.dumps(diag_res, ensure_ascii=False, indent=2))
                return 0
            if args.mermaid:
                print(format_toolchain_mermaid(result))
                return 0
            if args.plan:
                print(json.dumps(format_pipeline_plan(result), ensure_ascii=False, indent=2))
                return 0
            if args.toon:
                print(format_toolchain_toon(result))
                return 0
            if not args.json:
                print(f"Toolchain: {result['input']} -> {result['output']} (znaleziono: {result['count']}, {result['elapsed_ms']} ms)")
                for i, tc in enumerate(result["toolchains"], 1):
                    stages = " -> ".join(tc.get("stages", []))
                    print(f"\n{i}. Długość: {tc['length']} | Etapy: {stages}")
                    for step in tc["steps"]:
                        in_s = ",".join(step["inputs"])
                        out_s = ",".join(step["outputs"])
                        print(f"   [{step['stage']}] {step['project']}: {step['description']}")
                        print(f"       I/O: ({in_s}) -> ({out_s})")
                        if step.get("evidence"):
                            ev = step["evidence"]
                            print(f"       Dowód: {ev.get('uri', ev.get('path', ''))}")
                return 0
        elif args.command == "diagnose-gap":
            result = diagnose_pipeline_gap(
                args.db, args.input, args.output, args.max_depth,
                via=args.via, stage=args.stage, max_effect=args.max_effect,
            )
            if args.toon:
                print(format_gap_toon(result))
                return 0
            if not args.json:
                print(f"Diagnostyka luki: {result['input']} -/-> {result['output']} ({result['status']})")
                print(f"Podsumowanie: {result['summary']}")
                if result['source_produced_types']:
                    print(f"Osiągalne wyjścia ze źródła: {', '.join(result['source_produced_types'])}")
                if result['sink_required_types']:
                    print(f"Wymagane wejścia dla celu: {', '.join(result['sink_required_types'])}")
                if result['suggested_adaptations']:
                    print("Sugerowane adaptacje we flocie:")
                    for a in result['suggested_adaptations']:
                        print(f"  - {a['project']}: {a['description']}")
                return 0
        elif args.command == "validate-plan":
            if args.file == "-":
                raw = sys.stdin.read()
            else:
                raw = Path(args.file).read_text(encoding="utf-8")
            plan = json.loads(raw)
            result = validate_pipeline_plan(plan)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["valid"] else 1
        elif args.command == "simulate-plan":
            if args.file == "-":
                raw = sys.stdin.read()
            else:
                raw = Path(args.file).read_text(encoding="utf-8")
            plan = json.loads(raw)
            result = simulate_pipeline_execution(plan)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["success"] else 1
        elif args.command == "projects":
            result = projects(args.db, args.pattern, args.limit)
        elif args.command == "outdated":
            result = scan_outdated_dependencies(
                root=args.root,
                project_pattern=args.project,
                organizations=tuple(args.org),
                ecosystem=args.ecosystem,
                bump_type_filter=args.type,
                workers=args.workers,
                offline=args.offline,
            )
            if args.toon:
                print(format_outdated_toon(result))
                return 0
            if not args.json:
                print(format_outdated_console(result, summary_only=args.summary))
                return 0
        elif args.command == "extract-intent":
            from .intent_code import extract_project_code_intents, format_code_intents_toon, filter_code_intents
            from .intent_adapters import adapt
            schema = extract_project_code_intents(args.path)
            if not schema:
                print(f"Nie znaleziono modułów Pythona w {args.path}", file=sys.stderr)
                return 1
            doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "live"}
            records, quality, gaps = adapt(doc)
            role_filter = getattr(args, "role", None)
            stage_filter = getattr(args, "stage", None)
            if role_filter or stage_filter:
                records = filter_code_intents(records, role=role_filter, stage=stage_filter)
            user_q = getattr(args, "query", None)
            if getattr(args, "rerank", False) and user_q and records:
                try:
                    from .decision_adapter import d1_reranker
                    cands = [
                        {
                            "id": f"{r.get('target', {}).get('symbol', 'fn')}-{i}",
                            "project": str(args.path).rstrip("/").split("/")[-1],
                            "operation_uri": r.get("target", {}).get("symbol"),
                            "description": r.get("description"),
                            "capabilities": r.get("capabilities"),
                            "_rec": r,
                        }
                        for i, r in enumerate(records[:64])
                    ]
                    rankings = d1_reranker(user_q, cands, model=args.model)
                    score_map = {rk["id"]: rk for rk in rankings}
                    for c in cands:
                        rk = score_map.get(c["id"])
                        if rk:
                            c["_rec"]["rerank_score"] = rk["score"]
                            c["_rec"]["rerank_reason"] = rk["reason"]
                    records.sort(key=lambda r: r.get("rerank_score", 0.0), reverse=True)
                except Exception as exc:
                    logger.debug("Code intent rerank failed: %s", exc)
            result = {
                "schema": "subactor.search/code-intents/v1",
                "path": str(args.path),
                "role_filter": role_filter,
                "stage_filter": stage_filter,
                "modules_count": len(schema.get("modules", [])),
                "records_count": len(records),
                "records": records,
            }
            if args.toon:
                print(format_code_intents_toon(result))
                return 0
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            print(f"Wyodrębniono {len(records)} intencji kodu z {args.path} ({len(schema.get('modules', []))} modułów):")
            for r in records[:20]:
                target = r.get("target", {})
                sym = target.get("symbol", "")
                fpath = target.get("reported_file", "").split("/")[-1]
                caps = ", ".join(r.get("capabilities", []))
                print(f"  [{r.get('stage')}] {sym} ({fpath}) -> [{caps}]")
                if r.get("rerank_score") is not None:
                    print(f"      Ranking LLM: {r['rerank_score']:.4f} - {r.get('rerank_reason', '')}")
                elif r.get("description"):
                    print(f"      {r['description'][:80]}")
            if len(records) > 20:
                print(f"  ... i {len(records) - 20} kolejnych intencji")
            return 0
        elif args.command == "status":
            result = status(args.db)
        elif args.command == "mcp":
            return run_stdio(args.db)
        elif args.command == "benchmark":
            result = benchmark(args.db, args.rounds)
        else:
            status(args.db)
            server = make_server(args.db, port=args.port)
            print(f"http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            finally:
                server.server_close()
            return 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "benchmark" and not result["within_budget"]:
            return 1
        if args.command == "index" and (result["failed"] or result.get("intents", {}).get("failed")):
            return 1
        if args.command == "index-intents" and result["failed"]:
            return 1
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
