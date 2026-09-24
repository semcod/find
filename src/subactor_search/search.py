"""Bounded retrieval and extractive answers, never an execution authority."""

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from .query import compile_query, match_expression
from .storage import connect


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


def ask(db_path, text, mode="auto", timeout=12):
    started = time.perf_counter()
    deadline = started + min(12, max(0.01, timeout))
    db = connect(db_path)
    db.set_progress_handler(lambda: int(time.perf_counter() > deadline), 1000)
    try:
        ids = [r[0] for r in db.execute("SELECT id FROM projects")]
        query = compile_query(text, ids, mode)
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
            # For a topic question, authoritative root manifests/README precede
            # implementation files that happen to discuss installation or tests.
            authority = ""
            if query.topic == "tasks":
                authority = "CAST(substr(d.path,16) AS INTEGER) DESC,d.start_line,"
            elif query.topic:
                authority = ("CASE WHEN d.path IN ('package.json','pyproject.toml','Cargo.toml','go.mod') "
                             "THEN " + ("0" if query.topic in {"stack", "dependencies", "config"} else "2") +
                             " WHEN lower(d.path)='readme.md' THEN 1 "
                             "WHEN d.kind='docs' THEN 3 ELSE 4 END,")
            sql = ("SELECT d.*,p.path AS project_path,p.head,p.indexed_at,"
                   "snippet(search_fts,0,'','',' … ',48) AS excerpt,bm25(search_fts,1,2,2) AS score "
                   "FROM search_fts JOIN documents d ON d.id=search_fts.rowid "
                   "JOIN projects p ON p.id=d.project WHERE search_fts MATCH ? AND " +
                   docs_where + " ORDER BY " + authority + "score,d.project,d.path,d.start_line LIMIT ?")
            rows = db.execute(sql, [expression] + docs_params + [query.limit]).fetchall()
        else:
            sql = ("SELECT d.*,p.path AS project_path,p.head,p.indexed_at,substr(d.body,1,1200) AS excerpt,"
                   "0 AS score FROM documents d JOIN projects p ON p.id=d.project WHERE " +
                   docs_where + " ORDER BY CASE WHEN lower(d.path)='readme.md' THEN 0 ELSE 1 END,"
                   "d.project,d.path,d.start_line LIMIT ?")
            rows = db.execute(sql, docs_params + [query.limit]).fetchall()
        evidence = []
        for i, row in enumerate(rows, 1):
            evidence.append({"id": i, "project": row["project"], "path": row["path"],
                             "kind": row["kind"], "line_start": row["start_line"], "line_end": row["end_line"],
                             "sha256": row["digest"], "head_at_index": row["head"],
                             "indexed_at": row["indexed_at"], "excerpt": row["excerpt"],
                             "local_path": str(Path(row["project_path"]) / row["path"]),
                             "uri": "source://"+ row["project"] + "/" + row["path"] + "#sha256=" + row["digest"]})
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
                lines.append(f'[{e["id"]}] {e["project"]} — {e["path"]}:{e["line_start"]}\n{e["excerpt"]}')
        return {"schema": "subactor.search/answer/v1", "status": "ok" if evidence else "no_evidence",
                "answer": "\n\n".join(lines), "answer_type": "extractive", "query": query.to_dict(),
                "dsl": query.dsl(), "projects": records, "evidence": evidence,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "limitations": ["Odpowiedź pochodzi z ograniczonego snapshotu plików.",
                                "Status ticketu jest deklaracją lokalnego checkoutu; nie sprawdzono terminalnych receipts ani innych worktrees.",
                                "Deklaracje dokumentacji i konfiguracji nie potwierdzają działania runtime.",
                                "NL v1 to jawne reguły i słownik PL/EN, bez modelu generatywnego."]}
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
