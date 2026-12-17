"""Typed retrieval over evidence records, independent of the full-text index."""
from fnmatch import fnmatch
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .intent_exemplars import format_exemplars_toon, select_capability_exemplars
from .intent_query import compile_intent, lexical_terms
from .query import fold
from .storage import connect


def explain_intent_match(record: dict, query, terms: tuple | list | set = (), words: set | None = None,
                         candidate_sources: list | None = None, hybrid_score: float | None = None) -> dict:
    matched_caps = [c for c in query.capabilities if c in record.get("capabilities", [])] if query.capabilities else record.get("capabilities", [])
    
    declared_inputs = record.get("inputs", [])
    inferred_inputs = record.get("inferred_inputs", [])
    if query.input:
        if any(fnmatch(inp, query.input) or fnmatch(query.input, inp) for inp in declared_inputs):
            input_mode = "declared"
            matched_inputs = [inp for inp in declared_inputs if fnmatch(inp, query.input) or fnmatch(query.input, inp)]
        elif any(fnmatch(inp, query.input) or fnmatch(query.input, inp) for inp in inferred_inputs):
            input_mode = "inferred"
            matched_inputs = [inp for inp in inferred_inputs if fnmatch(inp, query.input) or fnmatch(query.input, inp)]
        else:
            input_mode = "unmatched"
            matched_inputs = []
    else:
        input_mode = None
        matched_inputs = []

    declared_outputs = record.get("outputs", [])
    inferred_outputs = record.get("inferred_outputs", [])
    if query.output:
        if any(fnmatch(out, query.output) or fnmatch(query.output, out) for out in declared_outputs):
            output_mode = "declared"
            matched_outputs = [out for out in declared_outputs if fnmatch(out, query.output) or fnmatch(query.output, out)]
        elif any(fnmatch(out, query.output) or fnmatch(query.output, out) for out in inferred_outputs):
            output_mode = "inferred"
            matched_outputs = [out for out in inferred_outputs if fnmatch(out, query.output) or fnmatch(query.output, out)]
        else:
            output_mode = "unmatched"
            matched_outputs = []
    else:
        output_mode = None
        matched_outputs = []

    declared_effects = record.get("effects", [])
    if query.effect:
        matched_effects = [eff for eff in declared_effects if fnmatch(eff, query.effect) or fnmatch(query.effect, eff)]
    else:
        matched_effects = []

    if query.input or query.output:
        is_strictly_declared = (not query.input or input_mode == "declared") and (not query.output or output_mode == "declared")
        is_inferred = (input_mode == "inferred") or (output_mode == "inferred")
    else:
        is_strictly_declared = bool(declared_inputs or declared_outputs or record.get("status") == "declared")
        is_inferred = bool(inferred_inputs or inferred_outputs) and not is_strictly_declared

    matched_terms = [t for t in terms if words and t in words] if terms else []

    parts = []
    if matched_caps:
        parts.append(f"capabilities [{', '.join(matched_caps)}]")
    if query.input:
        parts.append(f"input '{query.input}' ({input_mode}: {', '.join(matched_inputs) if matched_inputs else query.input})")
    if query.output:
        parts.append(f"output '{query.output}' ({output_mode}: {', '.join(matched_outputs) if matched_outputs else query.output})")
    if query.effect:
        parts.append(f"effect '{query.effect}'")
    if matched_terms:
        parts.append(f"terms [{', '.join(matched_terms)}]")
    if query.domain:
        parts.append(f"domain '{record.get('domain')}'")
    if query.stage:
        parts.append(f"stage '{record.get('stage')}'")

    summary = f"Matched {', '.join(parts)}" if parts else "Matched default query criteria"

    return {
        "summary": summary,
        "matched_capabilities": matched_caps,
        "io": {
            "input": {
                "query": query.input or None,
                "mode": input_mode,
                "matched": matched_inputs,
                "declared": declared_inputs,
                "inferred": inferred_inputs,
            },
            "output": {
                "query": query.output or None,
                "mode": output_mode,
                "matched": matched_outputs,
                "declared": declared_outputs,
                "inferred": inferred_outputs,
            },
            "effect": {
                "query": query.effect or None,
                "matched": matched_effects,
                "declared": declared_effects,
            },
            "is_strictly_declared": is_strictly_declared,
            "is_inferred": is_inferred,
        },
        "lexical_terms": matched_terms,
        "domain": record.get("domain") if query.domain else None,
        "stage": record.get("stage") if query.stage else None,
        "source_hash": record.get("evidence", {}).get("sha256"),
        "schema_sha256": record.get("schema_sha256"),
        "candidate_sources": candidate_sources or [],
        "hybrid_score": hybrid_score,
        "contract_status": record.get("status", "declared"),
    }


def compute_hybrid_score(record: dict, query, terms: tuple | list | set = (), words: set | None = None) -> tuple[float, list[str]]:
    """Compute deterministic composite hybrid score and candidate sources."""
    sources = []

    # 1. Capability scoring (weight 0.40)
    matched_caps = [c for c in query.capabilities if c in record.get("capabilities", [])] if query.capabilities else record.get("capabilities", [])
    if query.capabilities:
        cap_ratio = len(matched_caps) / len(query.capabilities) if len(query.capabilities) > 0 else 0.0
        if matched_caps:
            sources.append("capability")
    else:
        cap_ratio = 1.0 if record.get("capabilities") else 0.5
        if record.get("capabilities"):
            sources.append("capability")

    # 2. Lexical scoring (weight 0.35)
    matched_terms = [t for t in terms if words and t in words] if terms else []
    if terms:
        lex_ratio = len(matched_terms) / len(terms) if len(terms) > 0 else 0.0
        if matched_terms:
            sources.append("lexical")
    else:
        lex_ratio = 1.0 if (record.get("description") or record.get("operation_uri")) else 0.5
        if record.get("description") or record.get("operation_uri"):
            sources.append("lexical")

    # 3. Structural scoring (weight 0.25)
    struct_score = 0.5
    is_declared = (record.get("status") == "declared" or record.get("basis") == "declared")
    has_schema = bool(record.get("schema_sha256"))
    has_io = bool(record.get("inputs") or record.get("outputs"))

    if is_declared:
        struct_score += 0.25
    if has_schema:
        struct_score += 0.15
    if has_io:
        struct_score += 0.10
    struct_score = min(1.0, struct_score)

    if is_declared or has_schema or query.stage or query.domain or query.input or query.output:
        sources.append("structural")

    if not sources:
        sources.append("structural")

    composite = (0.40 * cap_ratio) + (0.35 * lex_ratio) + (0.25 * struct_score)
    tie_breaker = min(0.01, float(record.get("priority", 0)) * 0.0001)
    final_score = round(min(1.0, composite + tie_breaker), 4)

    canonical_order = ["capability", "lexical", "structural"]
    ordered_sources = [s for s in canonical_order if s in sources]
    return final_score, ordered_sources


RERANK_CACHE_MAX_ENTRIES = 512
RERANK_CACHE: dict[str, list[dict]] = {}


def clear_rerank_cache():
    RERANK_CACHE.clear()


def make_rerank_cache_key(query_str: str, candidate_payloads: list[dict], model: str) -> str:
    key_data = {
        "query": query_str,
        "model": model,
        "candidates": [
            {
                "id": c.get("id"),
                "project": c.get("project"),
                "operation_uri": c.get("operation_uri"),
                "source_hash": c.get("source_hash"),
            }
            for c in candidate_payloads
        ],
    }
    raw = json.dumps(key_data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_rerank_output(raw_output: Any, valid_ids: set[str]) -> list[dict]:
    """Validate model output against bounded rerank schema."""
    if isinstance(raw_output, str):
        try:
            parsed = json.loads(raw_output)
        except Exception as exc:
            raise ValueError(f"rerank_invalid_json: {exc}")
    else:
        parsed = raw_output

    if isinstance(parsed, dict):
        for key in ("rankings", "results", "candidates", "items"):
            if key in parsed and isinstance(parsed[key], list):
                items = parsed[key]
                break
        else:
            raise ValueError("rerank_missing_list: output must contain a list of candidate rankings")
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise ValueError(f"rerank_invalid_type: expected list or dict with list, got {type(parsed).__name__}")

    validated = []
    seen_ids = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("rerank_item_not_dict")
        item_id = item.get("id") or item.get("project") or item.get("operation_uri")
        if not item_id or not isinstance(item_id, str):
            raise ValueError("rerank_item_missing_id")
        if item_id not in valid_ids:
            continue
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        score = item.get("score")
        if score is None or isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError(f"rerank_invalid_score_type: {score}")
        score_val = float(score)
        if not (0.0 <= score_val <= 1.0):
            raise ValueError(f"rerank_score_out_of_bounds: {score_val} not in 0.0..1.0")

        reason = item.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError("rerank_reason_not_string")
        if len(reason) > 300:
            raise ValueError(f"rerank_reason_too_long: {len(reason)} > 300 chars")

        validated.append({
            "id": item_id,
            "score": round(score_val, 4),
            "reason": reason.strip(),
        })

    return validated


def rerank_candidates(
    query_str: str,
    candidates: list[dict],
    rerank_fn=None,
    model: str = "local-rerank-v1",
) -> tuple[list[dict], dict]:
    """Rerank candidates using pluggable model with cache and offline fallback."""
    if not candidates:
        return candidates, {"enabled": True, "status": "executed", "model": model, "cached": False}

    candidate_payloads = []
    valid_ids = set()
    for c in candidates:
        proj = c.get("project", "")
        uri = c["match"].get("operation_uri") or ""
        cid = f"{proj}::{uri}" if uri else proj
        c["_temp_rerank_id"] = cid
        valid_ids.add(cid)
        valid_ids.add(proj)
        if uri:
            valid_ids.add(uri)
        candidate_payloads.append({
            "id": cid,
            "project": proj,
            "operation_uri": uri or None,
            "description": c["match"].get("description"),
            "capabilities": c["match"].get("capabilities"),
            "source_hash": c.get("match_explanation", {}).get("source_hash"),
            "hybrid_score": c.get("hybrid_score"),
        })

    cache_key = make_rerank_cache_key(query_str, candidate_payloads, model)
    if cache_key in RERANK_CACHE:
        cached_rankings = RERANK_CACHE[cache_key]
        ranking_map = {r["id"]: r for r in cached_rankings}
        for c in candidates:
            cid = c["_temp_rerank_id"]
            proj = c.get("project", "")
            uri = c["match"].get("operation_uri")
            matched_r = ranking_map.get(cid) or ranking_map.get(proj) or (ranking_map.get(uri) if uri else None)
            if matched_r:
                c["rerank_score"] = matched_r["score"]
                c["rerank_reason"] = matched_r["reason"]
            else:
                c["rerank_score"] = c.get("hybrid_score", 0.0)
                c["rerank_reason"] = ""
            c.pop("_temp_rerank_id", None)
        candidates.sort(key=lambda x: (x.get("rerank_score", 0.0), x.get("hybrid_score", 0.0)), reverse=True)
        return candidates, {"enabled": True, "status": "cached", "model": model, "cached": True}

    if rerank_fn is None:
        for c in candidates:
            c["rerank_score"] = c.get("hybrid_score", 0.0)
            c["rerank_reason"] = "offline fallback to deterministic hybrid score"
            c.pop("_temp_rerank_id", None)
        candidates.sort(key=lambda x: (x.get("hybrid_score", 0.0), x.get("_priority", 0)), reverse=True)
        return candidates, {"enabled": True, "status": "fallback_offline", "model": model, "cached": False}

    try:
        raw_output = rerank_fn(query_str, candidate_payloads, model=model)
        validated = validate_rerank_output(raw_output, valid_ids)
    except Exception as exc:
        for c in candidates:
            c["rerank_score"] = c.get("hybrid_score", 0.0)
            c["rerank_reason"] = f"fallback due to validation error: {str(exc)[:100]}"
            c.pop("_temp_rerank_id", None)
        candidates.sort(key=lambda x: (x.get("hybrid_score", 0.0), x.get("_priority", 0)), reverse=True)
        return candidates, {"enabled": True, "status": "fallback_validation_error", "model": model, "cached": False, "error": str(exc)}

    if len(RERANK_CACHE) >= RERANK_CACHE_MAX_ENTRIES:
        oldest_key = next(iter(RERANK_CACHE))
        RERANK_CACHE.pop(oldest_key, None)
    RERANK_CACHE[cache_key] = validated

    ranking_map = {r["id"]: r for r in validated}
    for c in candidates:
        cid = c["_temp_rerank_id"]
        proj = c.get("project", "")
        uri = c["match"].get("operation_uri")
        matched_r = ranking_map.get(cid) or ranking_map.get(proj) or (ranking_map.get(uri) if uri else None)
        if matched_r:
            c["rerank_score"] = matched_r["score"]
            c["rerank_reason"] = matched_r["reason"]
        else:
            c["rerank_score"] = c.get("hybrid_score", 0.0)
            c["rerank_reason"] = ""
        c.pop("_temp_rerank_id", None)

    candidates.sort(key=lambda x: (x.get("rerank_score", 0.0), x.get("hybrid_score", 0.0)), reverse=True)
    return candidates, {"enabled": True, "status": "executed", "model": model, "cached": False}


def benchmark_intent_retrieval(
    db_path,
    scenarios: list[dict],
    k: int = 5,
    rerank: bool = False,
    rerank_fn=None,
    model: str = "local-rerank-v1",
) -> dict:
    """Benchmark retrieval ranking quality and latency across scenarios."""
    if not scenarios:
        raise ValueError("scenarios cannot be empty")
    if k <= 0:
        raise ValueError("k must be greater than 0")

    precisions = []
    recalls = []
    reciprocal_ranks = []
    latencies_ms = []
    llm_calls = 0
    cached_calls = 0
    scenario_details = []

    for sc in scenarios:
        query_text = sc.get("query", "")
        expected = set(sc.get("expected_projects") or sc.get("expected_ids") or sc.get("relevant") or [])

        t0 = time.perf_counter()
        res = search_intents(db_path, query_text, rerank=rerank, rerank_fn=rerank_fn)
        elapsed = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed)

        rerank_meta = res.get("retrieval", {}).get("rerank")
        if rerank_meta:
            if rerank_meta.get("cached"):
                cached_calls += 1
            elif rerank_meta.get("status") == "executed":
                llm_calls += 1

        top_k_hits = res.get("results", [])[:k]

        def matches_expected(hit):
            p = hit.get("project", "")
            uri = hit["match"].get("operation_uri", "")
            return p in expected or uri in expected or (f"{p}::{uri}") in expected

        hits_in_k = sum(1 for hit in top_k_hits if matches_expected(hit))
        p_at_k = hits_in_k / k if k > 0 else 0.0
        r_at_k = hits_in_k / len(expected) if expected else 1.0
        precisions.append(p_at_k)
        recalls.append(r_at_k)

        rr = 0.0
        for rank_idx, hit in enumerate(top_k_hits, 1):
            if matches_expected(hit):
                rr = 1.0 / rank_idx
                break
        reciprocal_ranks.append(rr)

        scenario_details.append({
            "query": query_text,
            "expected_count": len(expected),
            "hits_in_k": hits_in_k,
            "precision_at_k": round(p_at_k, 4),
            "recall_at_k": round(r_at_k, 4),
            "reciprocal_rank": round(rr, 4),
            "latency_ms": round(elapsed, 3),
        })

    latencies_sorted = sorted(latencies_ms)
    p50_idx = int(0.50 * len(latencies_sorted))
    p95_idx = min(len(latencies_sorted) - 1, int(0.95 * len(latencies_sorted)))
    p50_latency = latencies_sorted[p50_idx]
    p95_latency = latencies_sorted[p95_idx]

    mean_precision = sum(precisions) / len(precisions) if precisions else 0.0
    mean_recall = sum(recalls) / len(recalls) if recalls else 0.0
    mrr = sum(reciprocal_ranks) / len(reciprocal_ranks) if reciprocal_ranks else 0.0

    return {
        "schema": "subactor.search/retrieval-benchmark/v1",
        "k": k,
        "rerank": rerank,
        "metrics": {
            "mean_precision_at_k": round(mean_precision, 4),
            "mean_recall_at_k": round(mean_recall, 4),
            "mrr": round(mrr, 4),
            "p50_latency_ms": round(p50_latency, 3),
            "p95_latency_ms": round(p95_latency, 3),
            "mean_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 3),
        },
        "cost": {
            "llm_calls": llm_calls,
            "cached_calls": cached_calls,
            "estimated_cost_usd": round(llm_calls * 0.0001, 6),
        },
        "scenario_count": len(scenarios),
        "details": scenario_details,
    }


def search_intents(db_path, text, mode='auto', io=None, rerank=None, rerank_fn=None, limit=None, cohort=None, model="local-rerank-v1"):
    start = time.perf_counter()
    query = compile_intent(text, mode)
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 50):
            raise ValueError("limit musi być w zakresie 1..50.")
        query.limit = limit
    if io in ('declared', 'inferred'):
        query.io = io
    is_rerank = query.rerank if rerank is None else bool(rerank)
    query.rerank = is_rerank
    use_hybrid = is_rerank

    db = connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='intent_terms'").fetchone():
            raise ValueError('Brak indeksu intencji. Uruchom: subactor-search index-intents')

        toolchain_result = None
        plan_result = None
        mermaid_result = None
        gap_result = None
        if query.chain_endpoints:
            c_in, c_out = query.chain_endpoints
            tc_res = find_toolchains(
                db_path, c_in, c_out, limit=query.limit,
                stage=query.stage or None, max_effect=query.effect or None,
            )
            toolchain_result = tc_res
            if tc_res.get("count", 0) > 0:
                plan_result = format_pipeline_plan(tc_res)
                mermaid_result = format_toolchain_mermaid(tc_res)
            else:
                gap_result = diagnose_pipeline_gap(
                    db_path, c_in, c_out,
                    stage=query.stage or None, max_effect=query.effect or None,
                )

        terms = lexical_terms(query.text)
        def _record_lexical_text(record: dict) -> str:
            target = record.get('target') or {}
            sym = target.get('symbol', '') if isinstance(target, dict) else ''
            rep_file = target.get('reported_file', '') if isinstance(target, dict) else ''
            sym_words = sym.replace('_', ' ') if sym else ''
            file_words = rep_file.replace('_', ' ').replace('.', ' ').replace('/', ' ') if rep_file else ''
            return ' '.join(p for p in (record.get('description', ''), record.get('operation_uri', ''), sym, sym_words, rep_file, file_words) if p)

        if terms:
            def lexical_match(body):
                folded_body = fold(body)
                if not all(term in folded_body for term in terms):
                    return 0
                record = json.loads(body)
                words = set(lexical_terms(_record_lexical_text(record)))
                return int(all(term in words for term in terms))
            db.create_function('intent_lexical_match', 1, lexical_match, deterministic=True)

            def lexical_match_any(body):
                folded_body = fold(body)
                if not any(term in folded_body for term in terms):
                    return 0
                record = json.loads(body)
                words = set(lexical_terms(_record_lexical_text(record)))
                return int(any(term in words for term in terms))
            db.create_function('intent_lexical_match_any', 1, lexical_match_any, deterministic=True)

        hard_clauses = ["c.project GLOB ?", "c.project GLOB ?"]
        hard_params = [query.project, query.org + '/*']
        if query.domain:
            hard_clauses.append("json_extract(c.body, '$.domain') GLOB ?")
            hard_params.append(query.domain)
        if query.stage:
            hard_clauses.append("json_extract(c.body, '$.stage') GLOB ?")
            hard_params.append(query.stage)
        for field, value in [('inputs', query.input), ('outputs', query.output), ('effects', query.effect)]:
            if value:
                # I/O types projected from the vocabulary stay explicitly marked as inferred.
                paths = [field] if field == 'effects' or query.io == 'declared' else [field, 'inferred_' + field]
                comparator = 'GLOB' if ('*' in value or '?' in value) else '='
                hard_clauses.append('(' + ' OR '.join(
                    f"EXISTS(SELECT 1 FROM json_each(c.body,'$.{path}') WHERE value {comparator} ?)" for path in paths) + ')')
                hard_params.extend([value] * len(paths))

        if use_hybrid:
            channel_clauses = []
            channel_params = []
            if query.capabilities:
                cap_placeholders = ','.join('?' for _ in query.capabilities)
                channel_clauses.append(f"c.id IN (SELECT record_id FROM intent_terms WHERE term IN ({cap_placeholders}))")
                channel_params.extend(query.capabilities)
            if terms:
                channel_clauses.append("intent_lexical_match_any(c.body)=1")

            if channel_clauses:
                sql = f'''SELECT c.body,c.priority,p.* FROM intent_records c
                  JOIN intent_projects p ON p.id=c.project
                  WHERE ({' AND '.join(hard_clauses)}) AND ({' OR '.join(channel_clauses)})
                  ORDER BY c.priority DESC,p.id,c.id'''
                params = [*hard_params, *channel_params]
            else:
                sql = f'''SELECT c.body,c.priority,p.* FROM intent_records c
                  JOIN intent_projects p ON p.id=c.project
                  WHERE {' AND '.join(hard_clauses)}
                  ORDER BY c.priority DESC,p.id,c.id'''
                params = hard_params
        else:
            placeholders = ','.join('?' for _ in query.capabilities)
            if query.capabilities:
                params = [*query.capabilities, *hard_params, len(query.capabilities)]
                sql = f'''WITH matched AS (
                  SELECT c.id FROM intent_terms t JOIN intent_records c ON c.id=t.record_id
                  WHERE t.term IN ({placeholders}) AND {' AND '.join(hard_clauses)}
                  GROUP BY c.id HAVING count(DISTINCT t.term)=?
                ) SELECT c.body,c.priority,p.* FROM matched m JOIN intent_records c ON c.id=m.id
                  JOIN intent_projects p ON p.id=c.project WHERE 1=1'''
            else:
                if query.chain_endpoints and not terms and not query.domain and not query.stage:
                    tc_projects = list(dict.fromkeys(s["project"] for tc in (toolchain_result.get("toolchains") or []) for s in tc.get("steps", [])))
                    if tc_projects:
                        in_placeholders = ','.join('?' for _ in tc_projects)
                        sql = f'''SELECT c.body,c.priority,p.* FROM intent_records c
                          JOIN intent_projects p ON p.id=c.project WHERE c.project IN ({in_placeholders})'''
                        params = list(tc_projects)
                    else:
                        sql = '''SELECT c.body,c.priority,p.* FROM intent_records c
                          JOIN intent_projects p ON p.id=c.project WHERE 1=0'''
                        params = []
                else:
                    sql = f'''SELECT c.body,c.priority,p.* FROM intent_records c
                      JOIN intent_projects p ON p.id=c.project WHERE {' AND '.join(hard_clauses)}'''
                    params = hard_params
            if terms:
                sql += ' AND intent_lexical_match(c.body)=1'
            sql += ' ORDER BY c.priority DESC,p.id,c.id'

        results, seen = [], set()
        candidate_pool = []
        for row in db.execute(sql, params):
            record = json.loads(row['body'])
            target = record.get('target') or {}
            op_key = (
                record.get('operation_uri')
                or (target.get('symbol') if isinstance(target, dict) else '')
                or (target.get('reported_file') if isinstance(target, dict) else '')
                or ''
            )
            identity = (row['id'], op_key) if (terms or use_hybrid) else row['id']
            if identity in seen:
                continue
            seen.add(identity)
            ev = record['evidence']
            ev['uri'] = (Path(row['path']) / ev['path']).as_uri() + '#L' + str(ev['line_start'])
            quality = []
            for event in json.loads(row['quality']):
                if event['repository'] == row['id']:
                    quality.append({**event, 'head_matches': bool(row['head'] and event.get('head_sha') == row['head'])})
            words = set(lexical_terms(_record_lexical_text(record)))
            score, sources = compute_hybrid_score(record, query, terms, words)
            explanation = explain_intent_match(record, query, terms, words, candidate_sources=sources, hybrid_score=score)
            hit = {
                'project': row['id'], 'head': row['head'], 'indexed_at': row['indexed_at'],
                'match': record, 'match_explanation': explanation, 'candidate_sources': sources,
                'hybrid_score': score, 'profile': json.loads(row['profile']),
                'coverage': json.loads(row['coverage']), 'quality': quality,
                '_priority': row['priority'],
            }
            if use_hybrid:
                candidate_pool.append(hit)
                if len(candidate_pool) >= max(query.limit * 10, 50):
                    break
            else:
                results.append(hit)
                if len(results) >= query.limit:
                    break

        rerank_meta = None
        if use_hybrid:
            if is_rerank:
                candidate_pool, rerank_meta = rerank_candidates(query.dsl(), candidate_pool, rerank_fn=rerank_fn, model=model or "local-rerank-v1")
            else:
                candidate_pool.sort(key=lambda x: (x.get("hybrid_score", 0.0), x.get("_priority", 0)), reverse=True)
            for c in candidate_pool:
                c.pop("_priority", None)
            results = candidate_pool[:query.limit]
        else:
            for r in results:
                r.pop("_priority", None)

        basis = (
            'hybrid_candidate_retrieval'
            if is_rerank
            else (
                'toolchain_composition'
                if (query.chain_endpoints and not query.capabilities and not terms)
                else (
                    ('capability_and_lexical_tokens' if query.capabilities else 'lexical_tokens')
                    if terms
                    else ('capability_conjunction' if query.capabilities else ('stage_filter' if query.stage else ('domain_filter' if query.domain else 'io_filter')))
                )
            )
        )
        declared_hits = sum(1 for r in results if r["match_explanation"]["io"]["is_strictly_declared"])
        inferred_hits = sum(1 for r in results if r["match_explanation"]["io"]["is_inferred"])
        head_matched_hits = sum(1 for r in results if any(q.get("head_matches") for q in r.get("quality", [])))
        staleness_detected = any(r.get("head") and not any(q.get("head_matches") for q in r.get("quality", [])) for r in results)

        query_coverage = {
            "total_hits": len(results),
            "declared_io_hits": declared_hits,
            "inferred_io_hits": inferred_hits,
            "head_matched_hits": head_matched_hits,
            "staleness_detected": staleness_detected,
            "runtime_verified": False,
            "io_filter": query.io,
        }

        retrieval_info = {
            'basis': basis,
            'terms': list(terms),
            'semantic_equivalence_verified': False,
            'io_filter': query.io,
        }
        if rerank_meta is not None:
            retrieval_info['rerank'] = rerank_meta

        ret = {
            'schema': 'subactor.search/intent-result/v1',
            'status': 'ok' if (results or (toolchain_result and toolchain_result.get("count", 0) > 0)) else 'no_evidence',
            'retrieval': retrieval_info,
            'query_coverage': query_coverage,
            'dsl': query.dsl(),
            'uri': query.uri(),
            'query': query.to_dict(),
            'results': results,
            'elapsed_ms': round((time.perf_counter() - start) * 1000, 3),
            'limitations': [
                'Snapshot of declared capabilities and analyzer reports; runtime behavior is unverified.',
                'Controlled PL/EN vocabulary; inferred I/O kinds are labeled separately.',
                'Lexical matches are exact normalized tokens, not paraphrase or conversion-direction proof.',
                'Reflex events are advisory and do not affect ranking.',
            ],
        }
        if toolchain_result is not None:
            ret['toolchain'] = toolchain_result
            if plan_result is not None:
                ret['plan'] = plan_result
            if mermaid_result is not None:
                ret['mermaid'] = mermaid_result
            if gap_result is not None:
                ret['gap_diagnosis'] = gap_result
        if cohort is not None and query.capabilities:
            ret['exemplar_gap_policy'] = select_capability_exemplars(
                db_path,
                query.capabilities[0],
                cohort,
                accepted_intent=query.domain or None,
                input_type=query.input or None,
                output_type=query.output or None,
                io=query.io,
                effect=query.effect or None,
            )
        try:
            from .urtlog_bridge import maybe_emit_intent_search

            maybe_emit_intent_search(ret)
        except Exception:
            pass
        return ret
    finally:
        db.close()


def format_toon(result: dict) -> str:
    """Format intent result into Token-Oriented Object Notation (TOON) for LLMs."""
    results = result.get("results", [])
    status = result.get("status", "unknown")
    lines = [f"# toon: subactor.search/intent-result/v1 | status: {status} | count: {len(results)}"]
    if result.get("dsl"):
        lines.append(f"Q: {result['dsl']}")
    cov = result.get("query_coverage")
    if cov:
        lines.append(f"COV: declared={cov.get('declared_io_hits')}/{cov.get('total_hits')} inferred={cov.get('inferred_io_hits')} stale={str(cov.get('staleness_detected', False)).lower()}")
    rerank_info = result.get("retrieval", {}).get("rerank")
    if rerank_info and rerank_info.get("enabled"):
        lines.append(f"RERANK: status={rerank_info.get('status')} model={rerank_info.get('model')} cached={str(rerank_info.get('cached', False)).lower()}")
    if result.get("toolchain"):
        tc = result["toolchain"]
        lines.append(f"TC: {tc.get('input')} -> {tc.get('output')} (count: {tc.get('count', 0)})")
    if result.get("gap_diagnosis"):
        gap = result["gap_diagnosis"]
        lines.append(f"GAP: {gap.get('input')} -/-> {gap.get('output')} ({gap.get('status')})")
    lines.append(f"R[{len(results)}]:")
    for hit in results:
        m = hit.get("match", {})
        ev = m.get("evidence", {})
        expl = hit.get("match_explanation", {})
        io_expl = expl.get("io", {})
        caps = ",".join(m.get("capabilities", [])) or "-"
        lines.append(f"  - P: {hit.get('project', '')}")
        lines.append(f"    C: {caps}")
        if m.get("stage"):
            lines.append(f"    S: {m['stage']}")
        if m.get("domain"):
            lines.append(f"    O: {m['domain']}")
        in_mode = io_expl.get("input", {}).get("mode")
        out_mode = io_expl.get("output", {}).get("mode")
        if in_mode or out_mode:
            lines.append(f"    IO: in={in_mode or 'any'} out={out_mode or 'any'}")
        if hit.get("rerank_score") is not None:
            reason = hit.get("rerank_reason", "")
            reason_part = f" reason=\"{reason}\"" if reason else ""
            lines.append(f"    RANK: score={hit['rerank_score']:.3f}{reason_part}")
        elif hit.get("hybrid_score") is not None:
            lines.append(f"    SCORE: hybrid={hit['hybrid_score']:.3f}")
        if expl.get("summary"):
            lines.append(f"    M: {expl['summary']}")
        desc = m.get("description", "").replace("\n", " ").strip()
        lines.append(f"    D: {desc}")
        lines.append(f"    E: {ev.get('path', '')}#L{ev.get('line_start', 1)} | sha256:{ev.get('sha256', '')[:16]}...")
    return "\n".join(lines)


EFFECT_LEVELS = {
    "pure": 0,
    "none": 0,
    "read": 1,
    "read-only": 1,
    "write": 2,
    "controlled-effects": 3,
    "effects": 3,
    "system-effects": 4,
}
EFFECT_NAMES = {0: "pure", 1: "read", 2: "write", 3: "controlled-effects", 4: "system-effects"}
STAGE_ORDER = {"extract": 1, "validate": 2, "generate": 3, "execute": 4}


def find_toolchains(db_path, input_type, output_type, max_depth=2, limit=10, via=None, stage=None, max_effect=None):
    start = time.perf_counter()
    if not isinstance(input_type, str) or not input_type.strip() or len(input_type) > 100:
        raise ValueError("input musi mieć 1..100 znaków.")
    if not isinstance(output_type, str) or not output_type.strip() or len(output_type) > 100:
        raise ValueError("output musi mieć 1..100 znaków.")
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 3:
        raise ValueError("max_depth = 1..3")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise ValueError("limit = 1..20")
    if via is not None:
        if not isinstance(via, str) or not via.strip() or len(via) > 100:
            raise ValueError("via musi mieć 1..100 znaków.")
        via = via.strip()
    if stage is not None:
        if not isinstance(stage, str) or not stage.strip() or len(stage) > 50:
            raise ValueError("stage musi mieć 1..50 znaków.")
        stage = stage.strip().lower()
        if stage not in {"extract", "validate", "generate", "execute"} and not any(c in stage for c in "*?[]"):
            raise ValueError("stage musi być jednym z: extract, validate, generate, execute")
    max_effect_val = None
    if max_effect is not None:
        if not isinstance(max_effect, str) or max_effect.lower().strip() not in EFFECT_LEVELS:
            raise ValueError(f"max_effect musi być jednym z: {sorted(set(EFFECT_LEVELS))}")
        max_effect_val = EFFECT_LEVELS[max_effect.lower().strip()]

    db = connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='intent_records'").fetchone():
            raise ValueError('Brak indeksu intencji. Uruchom: subactor-search index-intents')

        sql = '''SELECT c.id, c.project, c.priority, c.body, p.path, p.head
                 FROM intent_records c
                 JOIN intent_projects p ON p.id = c.project'''
        rows = db.execute(sql).fetchall()

        STAGE_ORDER = {"extract": 1, "validate": 2, "generate": 3, "execute": 4}

        def node_effect_level(effects):
            if not effects:
                return 0
            return max(EFFECT_LEVELS.get(str(e).lower(), 3) for e in effects)

        def parse_node(row):
            b = json.loads(row['body'])
            ins = list(dict.fromkeys(b.get('inputs', []) + b.get('inferred_inputs', [])))
            outs = list(dict.fromkeys(b.get('outputs', []) + b.get('inferred_outputs', [])))
            ev = b.get('evidence', {})
            ev_uri = (Path(row['path']) / ev['path']).as_uri() + '#L' + str(ev.get('line_start', 1)) if 'path' in ev else ''
            effects = b.get('effects', [])
            return {
                'id': row['id'],
                'project': row['project'],
                'priority': row['priority'],
                'stage': b.get('stage', 'extract'),
                'capabilities': b.get('capabilities', []),
                'inputs': ins,
                'outputs': outs,
                'effects': effects,
                'effect_level': node_effect_level(effects),
                'description': b.get('description', ''),
                'domain': b.get('domain', ''),
                'evidence': {**ev, 'uri': ev_uri} if ev else {},
            }

        nodes = [parse_node(r) for r in rows]
        if max_effect_val is not None:
            nodes = [n for n in nodes if n['effect_level'] <= max_effect_val]

        def match_type(val, pattern):
            vl = val.lower()
            pl = pattern.lower()
            return fnmatch(vl, pl) or fnmatch(pl, vl)

        start_nodes = [n for n in nodes if any(match_type(i, input_type) for i in n['inputs'])]
        end_nodes = [n for n in nodes if any(match_type(o, output_type) for o in n['outputs'])]

        candidates = []
        seen = set()

        def make_step(node, step_idx, step_in, step_out):
            matching_in = next((i for i in node['inputs'] if match_type(i, step_in)), step_in)
            matching_out = next((o for o in node['outputs'] if match_type(o, step_out)), step_out)
            return {
                'step': step_idx,
                'project': node['project'],
                'stage': node['stage'],
                'capabilities': node['capabilities'],
                'inputs': node['inputs'],
                'outputs': node['outputs'],
                'effects': node['effects'],
                'domain': node['domain'],
                'connected_input': matching_in,
                'connected_output': matching_out,
                'description': node['description'],
                'evidence': node['evidence'],
            }

        # Depth 1:
        for node in start_nodes:
            if any(match_type(o, output_type) for o in node['outputs']):
                key = (1, node['project'], node['id'])
                if key not in seen:
                    seen.add(key)
                    s1 = make_step(node, 1, input_type, output_type)
                    candidates.append({
                        'input': s1['connected_input'],
                        'output': s1['connected_output'],
                        'length': 1,
                        'stages': [node['stage']],
                        'connections': [],
                        'steps': [s1],
                        'priority': node['priority'],
                        'regressive': 0,
                    })

        # Depth 2:
        if max_depth >= 2:
            for a in start_nodes:
                for b in end_nodes:
                    if a['id'] == b['id']:
                        continue
                    shared = [o for o in a['outputs'] if any(match_type(bi, o) for bi in b['inputs'])]
                    if shared:
                        mid = shared[0]
                        key = (2, a['id'], b['id'], mid)
                        if key not in seen:
                            seen.add(key)
                            reg = 1 if STAGE_ORDER.get(b['stage'], 2) < STAGE_ORDER.get(a['stage'], 2) else 0
                            s1 = make_step(a, 1, input_type, mid)
                            s2 = make_step(b, 2, mid, output_type)
                            candidates.append({
                                'input': s1['connected_input'],
                                'output': s2['connected_output'],
                                'length': 2,
                                'stages': [a['stage'], b['stage']],
                                'connections': [{'from_step': 1, 'to_step': 2, 'type': mid}],
                                'steps': [s1, s2],
                                'priority': a['priority'] + b['priority'],
                                'regressive': reg,
                            })

        # Depth 3:
        if max_depth >= 3:
            for a in start_nodes:
                for m in nodes:
                    if m['id'] == a['id']:
                        continue
                    shared_am = [o for o in a['outputs'] if any(match_type(mi, o) for mi in m['inputs'])]
                    if not shared_am:
                        continue
                    mid1 = shared_am[0]
                    for b in end_nodes:
                        if b['id'] == m['id'] or b['id'] == a['id']:
                            continue
                        shared_mb = [o for o in m['outputs'] if any(match_type(bi, o) for bi in b['inputs'])]
                        if not shared_mb:
                            continue
                        mid2 = shared_mb[0]
                        key = (3, a['id'], m['id'], b['id'], mid1, mid2)
                        if key not in seen:
                            seen.add(key)
                            reg = (1 if STAGE_ORDER.get(m['stage'], 2) < STAGE_ORDER.get(a['stage'], 2) else 0) + \
                                  (1 if STAGE_ORDER.get(b['stage'], 2) < STAGE_ORDER.get(m['stage'], 2) else 0)
                            s1 = make_step(a, 1, input_type, mid1)
                            s2 = make_step(m, 2, mid1, mid2)
                            s3 = make_step(b, 3, mid2, output_type)
                            candidates.append({
                                'input': s1['connected_input'],
                                'output': s3['connected_output'],
                                'length': 3,
                                'stages': [a['stage'], m['stage'], b['stage']],
                                'connections': [
                                    {'from_step': 1, 'to_step': 2, 'type': mid1},
                                    {'from_step': 2, 'to_step': 3, 'type': mid2},
                                ],
                                'steps': [s1, s2, s3],
                                'priority': a['priority'] + m['priority'] + b['priority'],
                                'regressive': reg,
                            })

        def match_step_via(s, pattern):
            p = pattern.lower()
            if fnmatch(s['project'].lower(), p):
                return True
            if fnmatch(s.get('domain', '').lower(), p):
                return True
            if any(fnmatch(cap.lower(), p) for cap in s.get('capabilities', [])):
                return True
            if fnmatch(s.get('description', '').lower(), p):
                return True
            return False

        def passes_filters(tc):
            steps = tc['steps']
            if stage is not None:
                if not any(fnmatch(s['stage'].lower(), stage.lower()) for s in steps):
                    return False
            if via is not None:
                if not any(match_step_via(s, via) for s in steps):
                    return False
            return True

        filtered = [c for c in candidates if passes_filters(c)]
        filtered.sort(key=lambda c: (c['length'], c['regressive'], -c['priority']))
        toolchains = [{k: v for k, v in c.items() if k not in ('regressive', 'priority')}
                      for c in filtered[:limit]]

        active_filters = {k: v for k, v in {'via': via, 'stage': stage, 'max_effect': max_effect}.items() if v is not None}
        return {
            'schema': 'subactor.search/toolchain-result/v1',
            'status': 'ok' if toolchains else 'no_toolchain',
            'input': input_type,
            'output': output_type,
            'max_depth': max_depth,
            'filters': active_filters,
            'count': len(toolchains),
            'elapsed_ms': round((time.perf_counter() - start) * 1000, 3),
            'toolchains': toolchains,
        }
    finally:
        db.close()


def format_toolchain_toon(result: dict) -> str:
    """Format toolchain composition search result into TOON for LLMs."""
    toolchains = result.get("toolchains", [])
    status = result.get("status", "unknown")
    inp = result.get("input", "")
    out = result.get("output", "")
    lines = [f"# toon: subactor.search/toolchain-result/v1 | status: {status} | count: {len(toolchains)}"]
    lines.append(f"I: {inp} -> O: {out}")
    if result.get("filters"):
        filt_str = " ".join(f"{k}:{v}" for k, v in result["filters"].items())
        lines.append(f"F: {filt_str}")
    lines.append(f"TC[{len(toolchains)}]:")
    for tc in toolchains:
        stages = " -> ".join(tc.get("stages", []))
        lines.append(f"  - L: {tc['length']} | stages: {stages}")
        for s in tc.get("steps", []):
            cap = s["capabilities"][0] if s.get("capabilities") else "-"
            in_s = s.get("connected_input", ",".join(s.get("inputs", [])))
            out_s = s.get("connected_output", ",".join(s.get("outputs", [])))
            lines.append(f"    {s['step']}. [{s['stage']}] {s['project']}: {cap} ({in_s} -> {out_s})")
            desc = s.get("description", "").replace("\n", " ").strip()
            lines.append(f"       D: {desc}")
            ev = s.get("evidence", {})
            if ev.get("path"):
                lines.append(f"       E: {ev.get('path')}#L{ev.get('line_start', 1)}")
    return "\n".join(lines)


def format_toolchain_mermaid(result: dict) -> str:
    """Format toolchain composition search result as a Mermaid flowchart."""
    toolchains = result.get("toolchains", [])
    if not toolchains:
        return 'flowchart LR\n  empty["Brak dopasowanych toolchainów"]'
    lines = ["flowchart LR"]
    for ti, tc in enumerate(toolchains, 1):
        lines.append(f'  subgraph tc{ti}["Łańcuch {ti} (kroki: {tc["length"]})"]')
        lines.append("    direction LR")
        steps = tc.get("steps", [])
        for si, s in enumerate(steps, 1):
            cap = s["capabilities"][0] if s.get("capabilities") else s["project"].split("/")[-1]
            proj = s["project"]
            stage = s["stage"]
            label = f"[{stage}] {proj}<br/>{cap}".replace('"', "'")
            lines.append(f'    tc{ti}_s{si}["{label}"]')
        for conn in tc.get("connections", []):
            f_idx = conn.get("from_step", 1)
            t_idx = conn.get("to_step", 2)
            c_type = conn.get("type", "")
            lines.append(f'    tc{ti}_s{f_idx} -->|"{c_type}"| tc{ti}_s{t_idx}')
        lines.append("  end")
    return "\n".join(lines)


def format_pipeline_plan(result: dict, index: int = 0) -> dict:
    """Export a selected toolchain as a structured pipeline execution plan."""
    toolchains = result.get("toolchains", [])
    if not toolchains or not (0 <= index < len(toolchains)):
        return {
            "schema": "subactor.pipeline/plan/v1",
            "status": "no_plan",
            "input": result.get("input", ""),
            "output": result.get("output", ""),
            "steps": [],
        }
    tc = toolchains[index]
    steps = []
    for i, s in enumerate(tc.get("steps", []), 1):
        step_entry = {
            "id": f"step-{i}",
            "step_id": f"step-{i}",
            "order": i,
            "stage": s.get("stage", "extract"),
            "project": s.get("project", ""),
            "capabilities": s.get("capabilities", []),
            "inputs": [s["connected_input"]] if "connected_input" in s else s.get("inputs", []),
            "outputs": [s["connected_output"]] if "connected_output" in s else s.get("outputs", []),
            "effects": s.get("effects", []),
            "description": s.get("description", ""),
            "depends_on": [f"step-{i-1}"] if i > 1 else [],
        }
        if s.get("evidence"):
            step_entry["evidence"] = s["evidence"]
        steps.append(step_entry)
    return {
        "schema": "subactor.pipeline/plan/v1",
        "status": "ok",
        "input": result.get("input", ""),
        "output": result.get("output", ""),
        "length": tc.get("length", len(steps)),
        "stages": tc.get("stages", []),
        "steps": steps,
    }


def _validate_not_dict(plan: Any) -> tuple[bool, dict[str, Any] | None]:
    if not isinstance(plan, dict):
        return True, {
            "schema": "subactor.pipeline/plan-validation/v1",
            "valid": False,
            "status": "invalid",
            "errors": ["Plan musi być obiektem JSON"],
            "warnings": [],
            "step_count": 0,
            "stages": [],
            "peak_effect": "unknown",
            "plan_input": "",
            "plan_output": "",
        }
    return False, None


def _validate_steps_type(
    plan: dict[str, Any], errors: list[str], warnings: list[str]
) -> tuple[bool, Any]:
    steps = plan.get("steps")
    if not isinstance(steps, list):
        errors.append("Brak listy kroków ('steps') w planie")
        return True, {
            "schema": "subactor.pipeline/plan-validation/v1",
            "valid": False,
            "status": "invalid",
            "errors": errors,
            "warnings": warnings,
            "step_count": 0,
            "stages": [],
            "peak_effect": "unknown",
            "plan_input": plan.get("input", ""),
            "plan_output": plan.get("output", ""),
        }
    return False, (steps,)


def _validate_empty(
    errors: list[str], plan: dict[str, Any], steps: list[Any], warnings: list[str]
) -> tuple[bool, dict[str, Any] | None]:
    if len(steps) == 0:
        errors.append("Plan nie zawiera żadnych kroków")
        return True, {
            "schema": "subactor.pipeline/plan-validation/v1",
            "valid": False,
            "status": "invalid",
            "errors": errors,
            "warnings": warnings,
            "step_count": 0,
            "stages": [],
            "peak_effect": "pure",
            "plan_input": plan.get("input", ""),
            "plan_output": plan.get("output", ""),
        }
    return False, None


def _plan_step_graph(
    errors: list[str], steps: list[Any]
) -> tuple[dict[Any, Any], dict[Any, list[Any]], dict[Any, Any]]:
    step_by_id = {}
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            errors.append(f"Krok #{i} nie jest obiektem JSON")
            continue
        s_id = s.get("id") or s.get("step_id")
        if not s_id:
            errors.append(f"Krok #{i} nie posiada identyfikatora ('id' lub 'step_id')")
            continue
        if s_id in step_by_id:
            errors.append(f"Zduplikowany identyfikator kroku: '{s_id}'")
        step_by_id[s_id] = s

    # Dependency graph & cycles
    adj = {}
    children = {s_id: [] for s_id in step_by_id}

    for s_id, s in step_by_id.items():
        deps = s.get("depends_on", [])
        if not isinstance(deps, list):
            errors.append(f"Krok '{s_id}': pole 'depends_on' musi być listą")
            continue
        valid_deps = []
        for d in deps:
            if d == s_id:
                errors.append(f"Krok '{s_id}' zależy od samego siebie (pętla)")
            elif d not in step_by_id:
                errors.append(f"Krok '{s_id}' zależy od niezdefiniowanego kroku '{d}'")
            else:
                valid_deps.append(d)
                children[d].append(s_id)
        adj[s_id] = valid_deps
    return adj, children, step_by_id


def _plan_cycle_errors(
    adj: dict[Any, list[Any]], step_by_id: dict[Any, Any], errors: list[str]
) -> None:
    visited = {}  # 0: unvisited, 1: visiting (in stack), 2: visited
    has_cycle = False
    cycle_nodes = []

    def dfs(node, path):
        nonlocal has_cycle
        visited[node] = 1
        path.append(node)
        for dep in adj.get(node, []):
            if visited.get(dep, 0) == 1:
                has_cycle = True
                cycle_idx = path.index(dep)
                cycle_nodes.append(" -> ".join(path[cycle_idx:] + [dep]))
            elif visited.get(dep, 0) == 0:
                dfs(dep, path)
        path.pop()
        visited[node] = 2

    for s_id in step_by_id:
        if visited.get(s_id, 0) == 0:
            dfs(s_id, [])

    if has_cycle:
        for c in cycle_nodes:
            errors.append(f"Wykryto cykliczną zależność w planie: {c}")


def _plan_effect_warnings(
    adj: dict[Any, list[Any]], step_by_id: dict[Any, Any], warnings: list[str]
) -> tuple[int, list[Any]]:
    def get_step_effect_level(effects):
        if not effects:
            return 0
        return max(EFFECT_LEVELS.get(str(e).lower(), 3) for e in effects)

    max_effect_found = 0
    stages_seen = []

    for s_id, s in step_by_id.items():
        st = s.get("stage", "extract")
        stages_seen.append(st)
        eff_lvl = get_step_effect_level(s.get("effects", []))
        if eff_lvl > max_effect_found:
            max_effect_found = eff_lvl
        if eff_lvl >= 4:
            warnings.append(f"Krok '{s_id}' ({s.get('project', '')}) posiada wysoki poziom uprawnień: system-effects")

        # Stage regressions relative to dependencies
        st_order = STAGE_ORDER.get(st.lower(), 2)
        for dep_id in adj.get(s_id, []):
            dep_step = step_by_id[dep_id]
            dep_st = dep_step.get("stage", "extract")
            dep_order = STAGE_ORDER.get(dep_st.lower(), 2)
            if st_order < dep_order:
                warnings.append(
                    f"Regresja etapu: krok '{s_id}' [{st}] wykonuje się po kroku '{dep_id}' [{dep_st}]"
                )

            # Data continuity
            dep_outs = dep_step.get("outputs", [])
            s_ins = s.get("inputs", [])
            if dep_outs and s_ins:
                type_connected = any(
                    any(fnmatch(out_t.lower(), in_t.lower()) or fnmatch(in_t.lower(), out_t.lower())
                        for in_t in s_ins)
                    for out_t in dep_outs
                )
                if not type_connected:
                    warnings.append(
                        f"Niezgodność typów danych: wyjścia '{dep_id}' ({','.join(dep_outs)}) "
                        f"nie pasują do wejść '{s_id}' ({','.join(s_ins)})"
                    )
    return max_effect_found, stages_seen


def _plan_io_warnings(
    plan: dict[str, Any],
    adj: dict[Any, list[Any]],
    step_by_id: dict[Any, Any],
    children: dict[Any, list[Any]],
    warnings: list[str],
) -> None:
    plan_in = plan.get("input")
    plan_out = plan.get("output")
    root_steps = [s for s_id, s in step_by_id.items() if not adj.get(s_id)]
    leaf_steps = [s for s_id, s in step_by_id.items() if not children.get(s_id)]

    if plan_in and root_steps:
        root_accepts = any(
            any(fnmatch(i.lower(), plan_in.lower()) for i in s.get("inputs", []))
            for s in root_steps
        )
        if not root_accepts:
            warnings.append(f"Żaden krok początkowy nie przyjmuje wejścia planu: '{plan_in}'")

    if plan_out and leaf_steps:
        leaf_produces = any(
            any(fnmatch(o.lower(), plan_out.lower()) for o in s.get("outputs", []))
            for s in leaf_steps
        )
        if not leaf_produces:
            warnings.append(f"Żaden krok końcowy nie generuje oczekiwanego wyjścia planu: '{plan_out}'")


def _plan_summary_fields(
    stages_seen: list[Any], max_effect_found: int
) -> tuple[str, list[Any]]:
    unique_stages = list(dict.fromkeys(stages_seen))
    peak_effect_str = EFFECT_NAMES.get(max_effect_found, "controlled-effects")
    return peak_effect_str, unique_stages


def validate_pipeline_plan(plan: dict) -> dict:
    """Validate pipeline plan topology, dependencies, type continuity and effects.

    Returns a structured validation result under schema subactor.pipeline/plan-validation/v1.
    """
    found, value_2 = _validate_not_dict(plan)
    if found:
        return value_2

    errors = []
    warnings = []

    expected_schema = "subactor.pipeline/plan/v1"
    plan_schema = plan.get("schema")
    if plan_schema != expected_schema:
        errors.append(f"Nieobsługiwany schemat: oczekiwano '{expected_schema}', otrzymano '{plan_schema}'")

    plan_status = plan.get("status")
    if plan_status != "ok":
        errors.append(f"Status planu to '{plan_status}', oczekiwano 'ok'")

    found, value_2 = _validate_steps_type(plan, errors, warnings)
    if found:
        return value_2
    steps, = value_2

    found, value_2 = _validate_empty(errors, plan, steps, warnings)
    if found:
        return value_2

    # Step ID tracking
    adj, children, step_by_id = _plan_step_graph(errors, steps)

    # Cycle detection via DFS
    _plan_cycle_errors(adj, step_by_id, errors)

    # Stage sequencing & Effect analysis
    max_effect_found, stages_seen = _plan_effect_warnings(adj, step_by_id, warnings)

    # Global input / output connection check
    _plan_io_warnings(plan, adj, step_by_id, children, warnings)

    peak_effect_str, unique_stages = _plan_summary_fields(stages_seen, max_effect_found)

    is_valid = len(errors) == 0
    return {
        "schema": "subactor.pipeline/plan-validation/v1",
        "valid": is_valid,
        "status": "valid" if is_valid else "invalid",
        "errors": errors,
        "warnings": warnings,
        "step_count": len(steps),
        "stages": unique_stages,
        "peak_effect": peak_effect_str,
        "plan_input": plan.get("input", ""),
        "plan_output": plan.get("output", ""),
    }


def _simulate_invalid(
    plan: Any, start: float, val: dict[str, Any]
) -> tuple[bool, dict[str, Any] | None]:
    if not val.get("valid"):
        return True, {
            "schema": "subactor.pipeline/simulation/v1",
            "status": "validation_failed",
            "success": False,
            "input": plan.get("input", "") if isinstance(plan, dict) else "",
            "output": plan.get("output", "") if isinstance(plan, dict) else "",
            "errors": val.get("errors", []),
            "warnings": val.get("warnings", []),
            "step_count": val.get("step_count", 0),
            "batch_count": 0,
            "concurrency_factor": 1.0,
            "max_concurrency": 0,
            "critical_path": [],
            "critical_path_length": 0,
            "stages": val.get("stages", []),
            "peak_effect": val.get("peak_effect", "unknown"),
            "batches": [],
            "artifacts": [],
            "unresolved_inputs": [],
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
        }
    return False, None


def _simulate_critical(
    batches: list[dict[str, Any]],
    levels: dict[str, int],
    step_by_id: dict[str, dict[str, Any]],
    critical_path: list[str],
) -> list[str]:
    if batches:
        last_batch_steps = batches[-1]["steps"]
        if last_batch_steps:
            curr_id = last_batch_steps[0]["id"]
            path = [curr_id]
            while True:
                curr_deps = step_by_id[curr_id].get("depends_on", [])
                if not curr_deps:
                    break
                curr_lvl = levels[curr_id]
                prev_dep = next((d for d in curr_deps if levels.get(d) == curr_lvl - 1), curr_deps[0])
                path.append(prev_dep)
                curr_id = prev_dep
            critical_path = list(reversed(path))
    return critical_path


def _simulate_level_graph(
    plan: dict[str, Any]
) -> tuple[dict[int, list[Any]], dict[Any, int], int, dict[Any, Any], list[Any]]:
    steps = plan.get("steps", [])
    step_by_id = {s.get("id") or s.get("step_id"): s for s in steps}

    # Topological level computation for DAG parallel batches
    levels = {}

    def get_level(s_id):
        if s_id in levels:
            return levels[s_id]
        deps = step_by_id[s_id].get("depends_on", [])
        if not deps:
            lvl = 0
        else:
            lvl = max(get_level(d) for d in deps) + 1
        levels[s_id] = lvl
        return lvl

    for s_id in step_by_id:
        get_level(s_id)

    max_level = max(levels.values()) if levels else 0
    level_to_steps = {}
    for s_id, s in step_by_id.items():
        lvl = levels[s_id]
        level_to_steps.setdefault(lvl, []).append(s)
    return level_to_steps, levels, max_level, step_by_id, steps


def _simulate_batch_setup(
    plan: dict[str, Any]
) -> tuple[set[str], set[str], list[dict[str, Any]], list[dict[str, Any]]]:
    plan_in = plan.get("input", "")
    available_artifacts = set()
    if plan_in:
        available_artifacts.add(plan_in.lower())

    all_artifacts_seen = set(available_artifacts)
    unresolved_inputs = []
    batches = []
    return all_artifacts_seen, available_artifacts, batches, unresolved_inputs


def _simulate_batches(
    all_artifacts_seen: set[str],
    available_artifacts: set[str],
    batches: list[dict[str, Any]],
    level_to_steps: dict[int, list[Any]],
    max_level: int,
    unresolved_inputs: list[dict[str, Any]],
) -> None:
    for lvl in range(max_level + 1):
        b_steps = level_to_steps.get(lvl, [])
        # Sort steps stably by order / id
        b_steps.sort(key=lambda s: (s.get("order", 0), s.get("id") or s.get("step_id", "")))

        step_summaries = []
        new_outputs_this_batch = set()

        for s in b_steps:
            s_id = s.get("id") or s.get("step_id")
            ins = s.get("inputs", [])
            outs = s.get("outputs", [])

            # Check input resolution against available artifacts
            for in_t in ins:
                in_low = in_t.lower()
                matched = any(
                    fnmatch(avail, in_low) or fnmatch(in_low, avail)
                    for avail in available_artifacts
                )
                if not matched:
                    unresolved_inputs.append({"step_id": s_id, "input": in_t, "batch": lvl + 1})

            for out_t in outs:
                new_outputs_this_batch.add(out_t.lower())
                all_artifacts_seen.add(out_t.lower())

            step_summaries.append({
                "id": s_id,
                "project": s.get("project", ""),
                "stage": s.get("stage", "extract"),
                "capabilities": s.get("capabilities", []),
                "inputs": ins,
                "outputs": outs,
                "effects": s.get("effects", []),
                "depends_on": s.get("depends_on", []),
            })

        # Outputs become available for downstream steps after this batch finishes
        available_artifacts.update(new_outputs_this_batch)

        batches.append({
            "batch": lvl + 1,
            "level": lvl,
            "step_count": len(b_steps),
            "steps": step_summaries,
        })


def _simulate_metrics(
    steps: list[Any],
    batches: list[dict[str, Any]],
    levels: dict[Any, int],
    step_by_id: dict[Any, Any],
) -> tuple[int, float, list[Any], int, int]:
    step_count = len(steps)
    batch_count = len(batches)
    concurrency_factor = round(step_count / batch_count, 2) if batch_count > 0 else 1.0
    max_concurrency = max((len(b["steps"]) for b in batches), default=0)

    # Compute critical path: trace longest path backwards from final batch
    critical_path = []
    critical_path = _simulate_critical(batches, levels, step_by_id, critical_path)
    return batch_count, concurrency_factor, critical_path, max_concurrency, step_count


def simulate_pipeline_execution(plan: dict) -> dict:
    """Simulate pipeline execution DAG order, concurrency batches and artifact dataflow.

    Returns a structured simulation report under schema subactor.pipeline/simulation/v1.
    """
    start = time.perf_counter()
    val = validate_pipeline_plan(plan)
    found, value_2 = _simulate_invalid(plan, start, val)
    if found:
        return value_2

    level_to_steps, levels, max_level, step_by_id, steps = _simulate_level_graph(plan)

    # Simulate execution batch by batch and trace artifacts
    all_artifacts_seen, available_artifacts, batches, unresolved_inputs = _simulate_batch_setup(
        plan,
    )

    _simulate_batches(
        all_artifacts_seen,
        available_artifacts,
        batches,
        level_to_steps,
        max_level,
        unresolved_inputs,
    )

    batch_count, concurrency_factor, critical_path, max_concurrency, step_count = _simulate_metrics(
        steps,
        batches,
        levels,
        step_by_id,
    )

    return {
        "schema": "subactor.pipeline/simulation/v1",
        "status": "completed",
        "success": True,
        "input": plan.get("input", ""),
        "output": plan.get("output", ""),
        "step_count": step_count,
        "batch_count": batch_count,
        "concurrency_factor": concurrency_factor,
        "max_concurrency": max_concurrency,
        "critical_path": critical_path,
        "critical_path_length": len(critical_path),
        "peak_effect": val.get("peak_effect", "pure"),
        "stages": val.get("stages", []),
        "batches": batches,
        "artifacts": sorted(all_artifacts_seen),
        "unresolved_inputs": unresolved_inputs,
        "warnings": val.get("warnings", []),
        "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
    }


def diagnose_pipeline_gap(
    db_path, input_type, output_type, max_depth=2, via=None, stage=None, max_effect=None
) -> dict:
    """Diagnose missing links and bridges between input and output in the capability graph.

    Returns structured gap analysis under schema subactor.pipeline/gap-diagnosis/v1.
    """
    start = time.perf_counter()
    if not isinstance(input_type, str) or not input_type.strip() or len(input_type) > 100:
        raise ValueError("input musi mieć 1..100 znaków.")
    if not isinstance(output_type, str) or not output_type.strip() or len(output_type) > 100:
        raise ValueError("output musi mieć 1..100 znaków.")
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or not 1 <= max_depth <= 3:
        raise ValueError("max_depth = 1..3")

    tc_res = find_toolchains(
        db_path, input_type, output_type, max_depth=max_depth, limit=5,
        via=via, stage=stage, max_effect=max_effect,
    )
    if tc_res.get("count", 0) > 0:
        return {
            "schema": "subactor.pipeline/gap-diagnosis/v1",
            "status": "connected",
            "has_gap": False,
            "gap_detected": False,
            "input": input_type,
            "output": output_type,
            "toolchains_count": tc_res["count"],
            "available_toolchains_count": tc_res["count"],
            "toolchains": tc_res["toolchains"],
            "sources": [],
            "sinks": [],
            "source_produced_types": [],
            "sink_required_types": [],
            "missing_bridges": [],
            "suggested_adaptations": [],
            "summary": f"Łańcuch narzędziowy istnieje ({tc_res['count']} ścieżek łączy '{input_type}' z '{output_type}').",
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
        }

    db = connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='intent_records'").fetchone():
            raise ValueError('Brak indeksu intencji. Uruchom: subactor-search index-intents')

        sql = '''SELECT c.id, c.project, c.priority, c.body, p.path, p.head
                 FROM intent_records c
                 JOIN intent_projects p ON p.id = c.project'''
        rows = db.execute(sql).fetchall()

        def node_effect_level(effects):
            if not effects:
                return 0
            return max(EFFECT_LEVELS.get(str(e).lower(), 3) for e in effects)

        def parse_node(row):
            b = json.loads(row['body'])
            ins = list(dict.fromkeys(b.get('inputs', []) + b.get('inferred_inputs', [])))
            outs = list(dict.fromkeys(b.get('outputs', []) + b.get('inferred_outputs', [])))
            effects = b.get('effects', [])
            return {
                'id': row['id'],
                'project': row['project'],
                'priority': row['priority'],
                'stage': b.get('stage', 'extract'),
                'capabilities': b.get('capabilities', []),
                'inputs': ins,
                'outputs': outs,
                'effects': effects,
                'effect_level': node_effect_level(effects),
                'description': b.get('description', ''),
                'domain': b.get('domain', ''),
            }

        nodes = [parse_node(r) for r in rows]
        if max_effect is not None:
            max_eff_val = EFFECT_LEVELS.get(max_effect.lower().strip(), 3)
            nodes = [n for n in nodes if n['effect_level'] <= max_eff_val]

        def match_type(a, b):
            al = a.lower()
            bl = b.lower()
            return fnmatch(al, bl) or fnmatch(bl, al)

        # 1. Forward horizon (sources accepting input_type)
        sources = [n for n in nodes if any(match_type(i, input_type) for i in n['inputs'])]
        source_produced = sorted(set(out for s in sources for out in s['outputs']))

        # 2. Backward horizon (sinks producing output_type)
        sinks = [n for n in nodes if any(match_type(o, output_type) for o in n['outputs'])]
        sink_required = sorted(set(inp for snk in sinks for inp in snk['inputs']))

        # 3. Missing bridges: combinations of source_produced to sink_required
        missing_bridges = []
        for sp in source_produced:
            for sr in sink_required:
                if sp.lower() != sr.lower():
                    missing_bridges.append({"from": sp, "to": sr})

        # 4. Suggested adaptations: nodes in fleet that take a source type or produce a sink type
        suggested_adaptations = []
        seen_ad = set()
        for n in nodes:
            takes_src = [sp for sp in source_produced if any(match_type(ni, sp) for ni in n['inputs'])]
            gives_snk = [sr for sr in sink_required if any(match_type(no, sr) for no in n['outputs'])]
            if takes_src or gives_snk:
                key = (n['project'], n['id'])
                if key not in seen_ad:
                    seen_ad.add(key)
                    suggested_adaptations.append({
                        "project": n['project'],
                        "capabilities": n['capabilities'],
                        "stage": n['stage'],
                        "description": n['description'],
                        "connects_source_types": takes_src,
                        "connects_sink_types": gives_snk,
                    })

        # Summary prose
        if not sources and not sinks:
            summary = f"Brak w flocie projektów przyjmujących wejście '{input_type}' oraz brak generujących wyjście '{output_type}'."
        elif not sources:
            summary = f"Brak w flocie projektów przyjmujących wejście '{input_type}'. Znaleziono {len(sinks)} projektów docelowych."
        elif not sinks:
            summary = f"Znaleziono {len(sources)} projektów przyjmujących '{input_type}', ale brak projektów generujących wyjście '{output_type}'."
        else:
            summary = (
                f"Luka w potoku: {len(sources)} projektów źródłowych produkuje typy [{', '.join(source_produced[:5])}], "
                f"lecz {len(sinks)} projektów docelowych wymaga [{', '.join(sink_required[:5])}]. "
                f"Brak bezpośredniego adaptera w grafie o głębokości do {max_depth}."
            )

        sources_summary = [
            {"project": s["project"], "capabilities": s["capabilities"], "stage": s["stage"], "outputs": s["outputs"]}
            for s in sources[:10]
        ]
        sinks_summary = [
            {"project": snk["project"], "capabilities": snk["capabilities"], "stage": snk["stage"], "inputs": snk["inputs"]}
            for snk in sinks[:10]
        ]

        return {
            "schema": "subactor.pipeline/gap-diagnosis/v1",
            "status": "gap_detected",
            "has_gap": True,
            "gap_detected": True,
            "input": input_type,
            "output": output_type,
            "toolchains_count": 0,
            "available_toolchains_count": 0,
            "sources": sources_summary,
            "sinks": sinks_summary,
            "source_produced_types": source_produced,
            "sink_required_types": sink_required,
            "missing_bridges": missing_bridges[:20],
            "suggested_adaptations": suggested_adaptations[:10],
            "summary": summary,
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
        }
    finally:
        db.close()


def format_gap_toon(gap: dict) -> str:
    """Format pipeline gap diagnosis into Token-Oriented Object Notation (TOON) for LLMs."""
    status = gap.get("status", "unknown")
    inp = gap.get("input", "")
    out = gap.get("output", "")
    lines = [f"# toon: subactor.pipeline/gap-diagnosis/v1 | status: {status}"]
    lines.append(f"GAP_DIAGNOSIS: {inp} -/-> {out}")
    lines.append(f"GAP_STATUS: {status}")
    if gap.get("summary"):
        lines.append(f"SUM: {gap['summary']}")
    src_types = gap.get("source_produced_types", [])
    if src_types:
        lines.append(f"SOURCE_TYPES: [{', '.join(src_types[:10])}]")
    snk_types = gap.get("sink_required_types", [])
    if snk_types:
        lines.append(f"SINK_TYPES: [{', '.join(snk_types[:10])}]")
    adaptations = gap.get("suggested_adaptations", [])
    if adaptations:
        lines.append(f"ADAPTATIONS[{len(adaptations)}]:")
        for a in adaptations[:5]:
            proj = a.get("project", "")
            caps = ",".join(a.get("capabilities", []))
            lines.append(f"  - {proj} ({caps})")
    return "\n".join(lines)


