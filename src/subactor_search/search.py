"""Bounded retrieval and extractive answers, never an execution authority."""

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from .query import compile_query, match_expression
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
        return [project_record(row) for row in db.execute(
            "SELECT * FROM projects WHERE id GLOB ? ORDER BY id LIMIT ?", (pattern, limit))]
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


def ask(db_path, text, mode="auto", timeout=12, limit=None, resolve_lifecycle=False):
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
        constraints, params = ["p.id GLOB ?", "p.id GLOB ?"], [query.project, query.org + "/*"]
        if query.lang:
            constraints.append("EXISTS(SELECT 1 FROM json_each(p.profile,'$.languages') WHERE lower(value)=lower(?))")
            params.append(query.lang)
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
                            intent_where = where.replace("p.", "ip.")
                            intent_sql = f"""
                                SELECT DISTINCT ir.project, ir.body 
                                FROM intent_records ir
                                JOIN intent_projects ip ON ip.id = ir.project
                                WHERE ({intent_where})
                            """
                            matching_intent_rows = db.execute(intent_sql, params).fetchall()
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

