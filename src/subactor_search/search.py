"""Bounded retrieval and extractive answers, never an execution authority."""

import json
import math
import re
import sqlite3
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .query import STOP, compile_query, fold, match_expression
from .storage import connect


# Long project-phrase OR lists make organization queries slower than the SQL
# scope filter. Keep the FTS prefilter for tiny slices only.
_FTS_SCOPE_LIMIT = 4


def snapshot_freshness(indexed_at, coverage, observed_at):
    age = (observed_at - datetime.fromisoformat(indexed_at)).total_seconds()
    return age, age > 86400 or bool(coverage.get("last_refresh_error"))


def project_record(row):
    data = dict(row)
    data["profile"] = json.loads(data["profile"])
    data["coverage"] = json.loads(data["coverage"])
    age, stale = snapshot_freshness(data["indexed_at"], data["coverage"], datetime.now(timezone.utc))
    data["age_seconds"] = round(age, 1)
    data["stale"] = stale
    data["currency"] = "indexed_snapshot_not_live_readback"
    return data


def projects(db_path, pattern="*", limit=100):
    if not 1 <= limit <= 10000:
        raise ValueError("limit = 1..10000")
    db = connect(db_path)
    try:
        if pattern == "*":
            rows = db.execute("SELECT * FROM projects ORDER BY id LIMIT ?", (limit,))
        else:
            rows = db.execute(
                "SELECT * FROM projects WHERE id GLOB ? "
                "OR EXISTS(SELECT 1 FROM json_each(profile,'$.aliases') WHERE value GLOB ?) "
                "OR COALESCE(json_extract(profile,'$.remote_origin'),'') GLOB ? "
                "ORDER BY id LIMIT ?",
                (pattern, pattern, pattern, limit),
            )
        return [project_record(row) for row in rows]
    finally:
        db.close()


_PROJECT_IDS_CACHE: dict[str, tuple[float, list[str]]] = {}


def clear_project_cache(db_path=None):
    global _PROJECT_IDS_CACHE
    if db_path is None:
        _PROJECT_IDS_CACHE.clear()
    else:
        _PROJECT_IDS_CACHE.pop(str(Path(db_path).expanduser().resolve()), None)


def _get_project_ids(db, db_path, max_age_seconds: float = 30.0) -> list[str]:
    key = str(Path(db_path).expanduser().resolve())
    now = time.monotonic()
    cached = _PROJECT_IDS_CACHE.get(key)
    if cached is not None and (now - cached[0]) < max_age_seconds:
        return cached[1]
    ids = [r[0] for r in db.execute("SELECT id FROM projects")]
    _PROJECT_IDS_CACHE[key] = (now, ids)
    return ids


def ask(db_path, text, mode="auto", timeout=12, limit=None, resolve_lifecycle=False, group_by_project=False):
    started = time.perf_counter()
    deadline = started + min(12, max(0.01, timeout))
    db = connect(db_path)
    db.set_progress_handler(lambda: int(time.perf_counter() > deadline), 1000)
    try:
        db.execute("BEGIN")  # Ranking, excerpts and metadata share one read snapshot.
        ids = _get_project_ids(db, db_path)
        query = compile_query(text, ids, mode)
        if limit is not None:
            if not isinstance(limit, int) or not (1 <= limit <= 50):
                raise ValueError("limit musi być w zakresie 1..50.")
            query.limit = limit
        effective_group = (bool(group_by_project) or query.group == "project") and query.group != "none"
        constraints, params = [], []
        intent_constraints, intent_params = [], []
        if query.project != "*":
            constraints.append(
                "(p.id GLOB ? OR EXISTS(SELECT 1 FROM json_each(p.profile,'$.aliases') WHERE value GLOB ?))"
            )
            params.extend([query.project, query.project])
            intent_constraints.append("ip.id GLOB ?")
            intent_params.append(query.project)
        else:
            constraints.append("p.id GLOB ?")
            params.append("*")
            intent_constraints.append("ip.id GLOB ?")
            intent_params.append("*")

        if query.org != "*":
            org_glob = query.org + "/*"
            constraints.append(
                "(p.id GLOB ? OR EXISTS(SELECT 1 FROM json_each(p.profile,'$.aliases') WHERE value GLOB ?))"
            )
            params.extend([org_glob, org_glob])
            intent_constraints.append("ip.id GLOB ?")
            intent_params.append(org_glob)
        else:
            constraints.append("p.id GLOB ?")
            params.append("*/*")
            intent_constraints.append("ip.id GLOB ?")
            intent_params.append("*/*")

        if query.lang:
            lang_cond = "EXISTS(SELECT 1 FROM json_each(p.profile,'$.languages') WHERE lower(value)=lower(?))"
            constraints.append(lang_cond)
            params.append(query.lang)
            intent_constraints.append(lang_cond.replace("p.", "ip."))
            intent_params.append(query.lang)

        where = " AND ".join(constraints)
        selected = db.execute("SELECT p.* FROM projects p WHERE " + where + " ORDER BY p.id LIMIT ?",
                              params + [query.limit]).fetchall()
        expression = match_expression(query)
        docs_where, docs_params = where, list(params)
        if query.kind:
            docs_where += " AND d.kind=?"
            docs_params.append(query.kind)
        if expression:
            roots = "d.path IN ('package.json','pyproject.toml','Cargo.toml','go.mod')"
            readme = "lower(d.path)='readme.md'"
            if effective_group:
                if query.topic == "tasks":
                    auth_select = "-CAST(substr(d.path,16) AS INTEGER)"
                    inner_order = "auth_rank, start_line, score, path"
                    outer_order = "auth_rank, start_line, score, project, path"
                elif query.topic:
                    auth_select = (
                        "CASE WHEN " + roots + " THEN "
                        + ("0" if query.topic in {"stack", "dependencies", "config"} else "2")
                        + " WHEN " + readme + " THEN 1 WHEN d.kind='docs' THEN 3 ELSE 4 END"
                    )
                    inner_order = "auth_rank, score, path, start_line"
                    outer_order = "auth_rank, score, project, path, start_line"
                else:
                    auth_select = "0"
                    inner_order = "score, path, start_line"
                    outer_order = "score, project, path, start_line"
                sql = (
                    "SELECT id FROM ("
                    "SELECT id, project, path, start_line, auth_rank, score, "
                    "ROW_NUMBER() OVER (PARTITION BY project ORDER BY " + inner_order + ") AS rn "
                    "FROM ("
                    "SELECT d.id, d.project, d.path, d.start_line, "
                    + auth_select + " AS auth_rank, bm25(search_fts,1,2,2) AS score "
                    "FROM search_fts JOIN documents d ON d.id=search_fts.rowid "
                    "JOIN projects p ON p.id=d.project "
                    "WHERE search_fts MATCH ? AND " + docs_where +
                    ")) WHERE rn=1 ORDER BY " + outer_order + " LIMIT ?"
                )
            else:
                authority = ""
                if query.topic == "tasks":
                    authority = "CAST(substr(d.path,16) AS INTEGER) DESC,d.start_line,"
                elif query.topic:
                    authority = ("CASE WHEN " + roots + " THEN " +
                                 ("0" if query.topic in {"stack", "dependencies", "config"} else "2") +
                                 " WHEN " + readme + " THEN 1 WHEN d.kind='docs' THEN 3 ELSE 4 END,")
                sql = ("SELECT d.id,bm25(search_fts,1,2,2) AS score FROM search_fts "
                       "JOIN documents d ON d.id=search_fts.rowid JOIN projects p ON p.id=d.project "
                       "WHERE search_fts MATCH ? AND " + docs_where +
                       " ORDER BY " + authority + "score,d.project,d.path,d.start_line LIMIT ?")
            ranked = []
            if selected:
                ranked = db.execute(sql, [expression] + docs_params + [query.limit]).fetchall()

            # Query relaxation fallback: if strict multi-term AND returns no results,
            # fall back to disjunctive (OR) scoring so partial matches with high BM25 rank.
            if not ranked and selected and query.text:
                raw_words = re.findall(r"\w+", query.text, re.UNICODE)
                if len(raw_words) > 1 and " OR " not in query.text:
                    relaxed_expr = match_expression(query, relaxed=True)
                    if relaxed_expr and relaxed_expr != expression:
                        ranked = db.execute(sql, [relaxed_expr] + docs_params + [query.limit]).fetchall()
                        if ranked:
                            expression = relaxed_expr
            rows = []
            if ranked:
                row_ids = [r["id"] for r in ranked]
                sql = ("SELECT d.*,p.path AS project_path,p.head,p.indexed_at,"
                       "snippet(search_fts,0,'','',' … ',48) AS excerpt "
                       "FROM search_fts JOIN documents d ON d.id=search_fts.rowid "
                       "JOIN projects p ON p.id=d.project WHERE search_fts MATCH ? AND search_fts.rowid IN (" +
                       ",".join("?" for _ in row_ids) + ")")
                by_id = {r["id"]: r for r in db.execute(sql, [expression] + row_ids)}
                rows = [by_id[i] for i in row_ids]

            # Intent bridging: if query expresses semantic capabilities, supplement rows
            # with projects providing those capabilities if not already present.
            if query.text and len(rows) < query.limit:
                try:
                    from .intent_query import concepts
                    detected_caps = concepts(query.text)
                    if detected_caps:
                        has_intent_tbl = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='intent_records'").fetchone()
                        if has_intent_tbl:
                            existing_projects = {r["project"] for r in rows}
                            intent_where = " AND ".join(intent_constraints)
                            intent_sql = f"""
                                SELECT DISTINCT ir.project, ir.body 
                                FROM intent_records ir
                                JOIN intent_projects ip ON ip.id = ir.project
                                WHERE ({intent_where})
                            """
                            matching_intent_rows = db.execute(intent_sql, intent_params).fetchall()
                            for irow in matching_intent_rows:
                                if len(rows) >= query.limit:
                                    break
                                proj_id = irow["project"]
                                if proj_id in existing_projects:
                                    continue
                                try:
                                    body_data = json.loads(irow["body"])
                                    r_caps = body_data.get("capabilities", [])
                                    if any(c in detected_caps for c in r_caps):
                                        doc_row = db.execute(
                                            "SELECT d.*, p.path AS project_path, p.head, p.indexed_at, substr(d.body,1,600) AS excerpt "
                                            "FROM documents d JOIN projects p ON p.id=d.project "
                                            "WHERE d.project=? ORDER BY CASE WHEN lower(d.path)='readme.md' THEN 0 ELSE 1 END LIMIT 1",
                                            (proj_id,)
                                        ).fetchone()
                                        if doc_row:
                                            rows.append(doc_row)
                                            existing_projects.add(proj_id)
                                except Exception:
                                    continue
                except Exception:
                    pass

        else:
            if effective_group:
                sql = (
                    "SELECT d.*,p.path AS project_path,p.head,p.indexed_at,substr(d.body,1,1200) AS excerpt,0 AS score "
                    "FROM ("
                    "SELECT d.id, ROW_NUMBER() OVER (PARTITION BY d.project ORDER BY "
                    "CASE WHEN lower(d.path)='readme.md' THEN 0 ELSE 1 END,d.path,d.start_line) AS rn "
                    "FROM documents d JOIN projects p ON p.id=d.project WHERE " + docs_where +
                    ") picked JOIN documents d ON d.id=picked.id JOIN projects p ON p.id=d.project "
                    "WHERE picked.rn=1 ORDER BY d.project,d.path,d.start_line LIMIT ?"
                )
            else:
                sql = ("SELECT d.*,p.path AS project_path,p.head,p.indexed_at,substr(d.body,1,1200) AS excerpt,"
                       "0 AS score FROM documents d JOIN projects p ON p.id=d.project WHERE " +
                       docs_where + " ORDER BY CASE WHEN lower(d.path)='readme.md' THEN 0 ELSE 1 END,"
                       "d.project,d.path,d.start_line LIMIT ?")
            rows = db.execute(sql, docs_params + [query.limit]).fetchall()
        evidence = []
        for i, row in enumerate(rows, 1):
            ev_item = {
                "id": i,
                "project": row["project"],
                "path": row["path"],
                "kind": row["kind"],
                "line_start": row["start_line"],
                "line_end": row["end_line"],
                "sha256": row["digest"],
                "head_at_index": row["head"],
                "indexed_at": row["indexed_at"],
                "excerpt": row["excerpt"],
                "local_path": str(Path(row["project_path"]) / row["path"]),
                "uri": "source://" + row["project"] + "/" + row["path"] + "#sha256=" + row["digest"],
            }
            if resolve_lifecycle and row["kind"] == "task":
                from .task_lifecycle import resolve_task_lifecycle

                ev_item["lifecycle"] = resolve_task_lifecycle(
                    repo_path=Path(row["project_path"]),
                    project_id=row["project"],
                    ticket_path=row["path"],
                    content=row["body"] if "body" in row.keys() else row.get("excerpt", ""),
                    head_sha=row["head"],
                )
            evidence.append(ev_item)
        # Return metadata for actual matches on a fleet query, not unrelated first alphabetic projects.
        if evidence:
            hit_ids = list(dict.fromkeys(e["project"] for e in evidence))
            selected = db.execute("SELECT * FROM projects WHERE id IN (" +
                                  ",".join("?" for _ in hit_ids) + ") ORDER BY id", hit_ids).fetchall()
        records = [project_record(r) for r in selected]
        lines = []
        if not evidence:
            lines.append("Brak pasujących dowodów w indeksie. To nie dowodzi braku funkcji w projekcie.")
        else:
            for e in evidence:
                prefix = f'[{e["id"]}] {e["project"]} — {e["path"]}:{e["line_start"]}'
                if "lifecycle" in e and isinstance(e["lifecycle"], dict):
                    lc = e["lifecycle"]
                    prefix += f' (declared: {lc.get("declared_status")}, observed: {lc.get("observed_lifecycle")})'
                lines.append(f'{prefix}\n{e["excerpt"]}')
        limitations = [
            "Odpowiedź pochodzi z ograniczonego snapshotu plików.",
            "Status zadań rozdziela deklarację od zaobserwowanego cyklu życia; terminalne kwity i rezerwacje są weryfikowane bez modyfikacji Planfile.",
            "Deklaracje dokumentacji i konfiguracji nie potwierdzają działania runtime.",
            "NL v1 to jawne reguły i słownik PL/EN, bez modelu generatywnego.",
        ]
        return {"schema": "subactor.search/answer/v1", "status": "ok" if evidence else "no_evidence",
                "answer": "\n\n".join(lines), "answer_type": "extractive", "query": query.to_dict(),
                "dsl": query.dsl(), "projects": records, "evidence": evidence,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "limitations": limitations}
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc):
            raise ValueError("Przekroczono budżet zapytania; zawęź project: lub org:.") from exc
        raise
    finally:
        db.close()


def status(db_path):
    """Report the entire stored index separately from the last scan's bounded scope."""
    db = connect(db_path)
    try:
        # Keep counters and scan metadata on one snapshot during concurrent indexing.
        db.execute("BEGIN")
        scan = db.execute("SELECT root,summary,finished_at FROM scans ORDER BY id DESC LIMIT 1").fetchone()
        observed_at = datetime.now(timezone.utc)
        coverage = {"scope": "all_indexed_projects", "currency": "indexed_snapshot_not_live_readback",
                    "fresh": 0, "stale": 0, "refresh_errors": 0,
                    "with_skipped_files": 0, "with_gaps": 0,
                    "checkout_kinds": {"primary": 0, "linked-worktree": 0, "filesystem": 0, "unknown": 0}}
        for row in db.execute("SELECT indexed_at,coverage FROM projects"):
            record = json.loads(row["coverage"])
            _, stale = snapshot_freshness(row["indexed_at"], record, observed_at)
            coverage["stale" if stale else "fresh"] += 1
            coverage["refresh_errors"] += bool(record.get("last_refresh_error"))
            coverage["with_skipped_files"] += any(record.get("skipped", {}).values())
            coverage["with_gaps"] += bool(record.get("gaps"))
            kind = record.get("checkout", {}).get("kind", "unknown")
            coverage["checkout_kinds"][kind if kind in coverage["checkout_kinds"] else "unknown"] += 1
        return {"projects": db.execute("SELECT count(*) FROM projects").fetchone()[0],
                "chunks": db.execute("SELECT count(*) FROM documents").fetchone()[0],
                "last_scan": json.loads(scan["summary"]) if scan else None,
                "last_scan_at": scan["finished_at"] if scan else None,
                "last_scan_root": scan["root"] if scan else None, "coverage": coverage}
    finally:
        db.close()


def format_toon(result: dict) -> str:
    """Format ask result into Token-Oriented Object Notation (TOON) for LLMs."""
    evidence = result.get("evidence", [])
    status = result.get("status", "unknown")
    lines = [f"# toon: subactor.search/answer/v1 | status: {status} | count: {len(evidence)}"]
    if result.get("dsl"):
        lines.append(f"Q: {result['dsl']}")
    lines.append(f"E[{len(evidence)}]:")
    for ev in evidence:
        lines.append(f"  - P: {ev.get('project', '')}")
        lines.append(f"    F: {ev.get('path', '')}#L{ev.get('line_start', 1)}-L{ev.get('line_end', 1)}")
        sha = ev.get("sha256") or ev.get("file_sha256", "")
        if sha:
            lines.append(f"    H: {sha[:16]}...")
        excerpt = ev.get("excerpt", "").strip().replace("\n", " ")
        if len(excerpt) > 120:
            excerpt = excerpt[:117] + "..."
        if excerpt:
            lines.append(f"    X: {excerpt}")
    return "\n".join(lines)


_DEP_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_TERM_RE = re.compile(r"[a-z0-9][a-z0-9_-]{2,39}")


def _normalize_dependencies(raw_deps):
    deps = set()
    for item in raw_deps or ():
        if not isinstance(item, str):
            continue
        match = _DEP_NAME_RE.match(item)
        if match:
            deps.add(match.group(1).lower())
    return deps


def _resolve_target_project(db, target_project):
    row = db.execute(
        "SELECT * FROM projects WHERE id=? "
        "OR EXISTS(SELECT 1 FROM json_each(profile,'$.aliases') WHERE value=?) "
        "OR json_extract(profile,'$.remote_origin')=? LIMIT 1",
        (target_project, target_project, target_project),
    ).fetchone()
    if row is not None:
        return row
    if "/" not in target_project:
        matches = db.execute(
            "SELECT * FROM projects WHERE id GLOB ? ORDER BY id LIMIT 9",
            ("*/" + target_project,),
        ).fetchall()
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            names = ", ".join(r["id"] for r in matches[:8])
            raise ValueError(f"Niejednoznaczny projekt: {names}. Podaj owner/repo.")
    raise ValueError(f"Nie znaleziono projektu w indeksie: {target_project}")


def _extract_project_features(row, doc_texts, intent_caps):
    profile = json.loads(row["profile"])
    pid = row["id"]
    weights = {}

    caps = set(intent_caps.get(pid, ()))
    for c in caps:
        weights["cap:" + c] = 3.0

    deps = _normalize_dependencies(profile.get("dependencies", []))
    for d in deps:
        weights["dep:" + d] = 2.0

    langs = {str(l).lower() for l in profile.get("languages", []) if isinstance(l, str) and l}
    for l in langs:
        weights["lang:" + l] = 1.0

    stds = {str(s).lower() for s in profile.get("standards", []) if isinstance(s, str) and s}
    for s in stds:
        weights["std:" + s] = 1.0

    parts = [
        str(profile.get("description") or ""),
        str(profile.get("summary") or ""),
        str(profile.get("readme_excerpt") or ""),
    ]
    parts.extend(doc_texts)
    tf = Counter()
    for chunk in parts:
        if not chunk:
            continue
        for tok in _TERM_RE.findall(fold(chunk)):
            if tok.isdigit() or tok in STOP:
                continue
            tf[tok] += 1
    terms = set()
    for tok, count in tf.items():
        terms.add(tok)
        weights["term:" + tok] = float(min(5, count))

    meta = {
        "project": pid,
        "description": str(profile.get("description") or ""),
        "languages": sorted(profile.get("languages", [])),
        "aliases": sorted(profile.get("aliases", [])),
        "remote_origin": profile.get("remote_origin"),
        "caps": caps,
        "deps": deps,
        "langs": langs,
        "terms": terms,
    }
    return weights, meta


def similar_projects(db_path, target_project, limit=10, org="*"):
    """Find repositories similar to target_project using weighted TF-IDF cosine similarity."""
    if not isinstance(target_project, str) or not target_project.strip() or len(target_project.strip()) > 200:
        raise ValueError("Podaj poprawną nazwę projektu docelowego (1..200 znaków).")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit musi być w zakresie 1..50.")
    if not isinstance(org, str) or not org.strip() or len(org.strip()) > 200:
        raise ValueError("Nieprawidłowy filtr org.")

    target_project = target_project.strip()
    org = org.strip()
    started = time.perf_counter()
    db = connect(db_path)
    try:
        db.execute("BEGIN")
        target_row = _resolve_target_project(db, target_project)
        target_id = target_row["id"]

        if org == "*":
            all_rows = db.execute("SELECT * FROM projects ORDER BY id").fetchall()
        else:
            org_glob = org + "/*"
            all_rows = db.execute(
                "SELECT * FROM projects WHERE id=? OR id GLOB ? "
                "OR EXISTS(SELECT 1 FROM json_each(profile,'$.aliases') WHERE value GLOB ?) "
                "ORDER BY id",
                (target_id, org_glob, org_glob),
            ).fetchall()

        candidate_ids = {r["id"] for r in all_rows}
        docs_by_proj = {pid: [] for pid in candidate_ids}
        doc_rows = db.execute(
            "SELECT project, body FROM ("
            "SELECT project, body, ROW_NUMBER() OVER (PARTITION BY project ORDER BY "
            "CASE WHEN lower(path)='readme.md' THEN 0 "
            "WHEN path IN ('pyproject.toml','package.json','Cargo.toml','go.mod') THEN 1 "
            "WHEN kind='docs' THEN 2 ELSE 3 END, id) AS rn "
            "FROM documents WHERE kind IN ('docs','config','code')"
            ") WHERE rn <= 2"
        ).fetchall()
        for dr in doc_rows:
            pid = dr["project"]
            if pid in docs_by_proj:
                docs_by_proj[pid].append(dr["body"][:2500])

        intent_caps = {}
        has_intent = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='intent_records'"
        ).fetchone()
        if has_intent:
            for irow in db.execute(
                "SELECT ir.project, it.term FROM intent_terms it "
                "JOIN intent_records ir ON ir.id = it.record_id"
            ):
                pid = irow["project"]
                if pid in candidate_ids:
                    intent_caps.setdefault(pid, set()).add(irow["term"])

        features = {}
        metas = {}
        df = Counter()
        for row in all_rows:
            pid = row["id"]
            w, meta = _extract_project_features(row, docs_by_proj.get(pid, ()), intent_caps)
            features[pid] = w
            metas[pid] = meta
            for feat in w:
                df[feat] += 1

        n_docs = max(1, len(all_rows))
        idf = {feat: math.log((n_docs + 1.0) / (count + 1.0)) + 1.0 for feat, count in df.items()}

        def vectorize(weights):
            vec = {feat: val * idf[feat] for feat, val in weights.items() if feat in idf}
            norm = math.sqrt(sum(v * v for v in vec.values()))
            return vec, norm

        target_vec, target_norm = vectorize(features[target_id])
        target_meta = metas[target_id]

        scored = []
        if target_norm > 0.0:
            for pid, weights in features.items():
                if pid == target_id:
                    continue
                cand_vec, cand_norm = vectorize(weights)
                if cand_norm == 0.0:
                    continue
                dot = 0.0
                shared_term_scores = []
                for feat, tw in target_vec.items():
                    cw = cand_vec.get(feat)
                    if cw is not None:
                        prod = tw * cw
                        dot += prod
                        if feat.startswith("term:"):
                            shared_term_scores.append((prod, feat[5:]))
                score = round(dot / (target_norm * cand_norm), 4)
                if score <= 0.0:
                    continue
                cmeta = metas[pid]
                shared_term_scores.sort(key=lambda item: (-item[0], item[1]))
                scored.append({
                    "project": pid,
                    "score": score,
                    "description": cmeta["description"],
                    "languages": cmeta["languages"],
                    "aliases": cmeta["aliases"],
                    "remote_origin": cmeta["remote_origin"],
                    "shared_capabilities": sorted(target_meta["caps"] & cmeta["caps"]),
                    "shared_dependencies": sorted(target_meta["deps"] & cmeta["deps"]),
                    "shared_languages": sorted(target_meta["langs"] & cmeta["langs"]),
                    "shared_terms": [t for _, t in shared_term_scores[:8]],
                })

        scored.sort(key=lambda item: (-item["score"], item["project"]))
        results = scored[:limit]
        return {
            "schema": "subactor.search/similar/v1",
            "status": "ok" if results else "no_evidence",
            "target": {
                "project": target_id,
                "description": target_meta["description"],
                "languages": target_meta["languages"],
                "aliases": target_meta["aliases"],
                "remote_origin": target_meta["remote_origin"],
            },
            "org": org,
            "count": len(results),
            "results": results,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
            "limitations": [
                "Podobieństwo wyliczane jest z ograniczonego snapshotu dokumentacji, zależności i intencji (TF-IDF cosinus).",
            ],
        }
    finally:
        db.close()


def format_similar_toon(result: dict) -> str:
    """Format similar_projects result into TOON for LLM consumption."""
    results = result.get("results", [])
    target = result.get("target", {}).get("project", "")
    lines = [
        f"# toon: subactor.search/similar/v1 | target: {target} | status: {result.get('status', 'unknown')} | count: {len(results)}",
        f"S[{len(results)}]:",
    ]
    for item in results:
        lines.append(f"  - P: {item.get('project', '')} | score: {item.get('score', 0):.4f}")
        if item.get("shared_capabilities"):
            lines.append(f"    C: {', '.join(item['shared_capabilities'])}")
        if item.get("shared_dependencies"):
            lines.append(f"    D: {', '.join(item['shared_dependencies'])}")
        if item.get("shared_terms"):
            lines.append(f"    T: {', '.join(item['shared_terms'])}")
    return "\n".join(lines)

