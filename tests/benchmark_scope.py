"""Compare local search revisions on one private SQLite backup.

Run with PYTHONPATH=src, --db PATH and --baseline-ref COMMIT. Only search.py
may differ from that revision, so both versions use identical query/storage
dependencies. This is an opt-in benchmark, not a wall-clock CI assertion.
"""

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import tempfile
import time
import types
from pathlib import Path

from subactor_search.search import ask


QUERIES = [
    "org:semcod topic:tests limit:5",
    "org:subactor topic:install limit:5",
    "org:autogrammar text:python limit:5",
    "project:semcod/search topic:tests limit:5",
    "org:semcod lang:Python topic:tests limit:5",
    "project:semcod/* topic:tasks limit:5",
    "text:sqlite limit:5",
]


def evidence_digest(result):
    # Exclude time-varying freshness/elapsed fields; retain the exact query,
    # ordered citations, excerpts, raw-file hashes and observed source HEADs.
    stable = {key: result[key] for key in ("status", "dsl", "query", "evidence")}
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--baseline-ref", required=True)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--query", action="append", help="Override the default query matrix")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100:
        parser.error("rounds must be 1..100")
    root = Path(__file__).resolve().parents[1]

    def git(*values):
        return subprocess.check_output(["git", "-C", str(root), *values], text=True).strip()

    base = git("rev-parse", "--verify", "--end-of-options", args.baseline_ref + "^{commit}")
    changed = git("diff", "--name-only", base, "--", "src/subactor_search").splitlines()
    if any(path != "src/subactor_search/search.py" for path in changed):
        parser.error("baseline must have identical query/storage dependencies")
    baseline = types.ModuleType("subactor_search.benchmark_baseline")
    baseline.__package__ = "subactor_search"
    source = git("show", base + ":src/subactor_search/search.py")
    exec(compile(source, "<baseline-search>", "exec"), baseline.__dict__)
    report = {
        "schema": "subactor.search/scope-benchmark/v1", "baseline": base,
        "candidate_head": git("rev-parse", "HEAD"),
        "candidate_search_sha256": hashlib.sha256((root / "src/subactor_search/search.py").read_bytes()).hexdigest(),
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "load_start": os.getloadavg() if hasattr(os, "getloadavg") else None,
        "method": "private backup; sequential paired library calls; alternating order; one warmup per version/query",
        "rounds": args.rounds, "queries": [],
    }
    with tempfile.TemporaryDirectory(prefix="search-scope-benchmark-") as directory:
        db_path = Path(directory) / "index.sqlite"
        source_db = sqlite3.connect(args.db.expanduser().resolve().as_uri() + "?mode=ro", uri=True)
        snapshot = sqlite3.connect(db_path)
        try:
            source_db.backup(snapshot)
            report["projects"] = snapshot.execute("SELECT count(*) FROM projects").fetchone()[0]
            report["chunks"] = snapshot.execute("SELECT count(*) FROM documents").fetchone()[0]
        finally:
            snapshot.close()
            source_db.close()
        for query in args.query or QUERIES:
            variants = [("baseline", baseline.ask), ("candidate", ask)]
            expected = evidence_digest(baseline.ask(db_path, query))
            parity = evidence_digest(ask(db_path, query)) == expected
            timings = {name: [] for name, _ in variants}
            for round_number in range(args.rounds):
                for name, function in variants[::1 if round_number % 2 == 0 else -1]:
                    start = time.perf_counter()
                    result = function(db_path, query)
                    timings[name].append((time.perf_counter() - start) * 1000)
                    parity &= evidence_digest(result) == expected
            medians = {name: statistics.median(values) for name, values in timings.items()}
            report["queries"].append({"query": query, "ms": timings, "median_ms": medians,
                                      "ratio": medians["baseline"] / medians["candidate"],
                                      "evidence_equal": parity, "evidence_sha256": expected})
    report["all_evidence_equal"] = all(row["evidence_equal"] for row in report["queries"])
    print(json.dumps(report, indent=2))
    return 0 if report["all_evidence_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
