"""Paired refresh benchmark with disposable indexes and exact projection parity.

Defaults to an isolated synthetic fleet, including one-file edits. --root reads
an existing fleet without modifying its files and measures unchanged refreshes
only. Both versions build their own private index before timed rounds. Run with
PYTHONPATH=src; timing is informational, output parity determines the exit code.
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
from unittest.mock import patch

from subactor_search import indexer
from subactor_search.search import ask


def projection_digest(path):
    with sqlite3.connect(path) as db:
        # Fingerprint format and freshness timestamps intentionally differ.
        rows = {
            "projects": db.execute(
                "SELECT id,root,path,head,profile,coverage FROM projects ORDER BY id").fetchall(),
            "documents": db.execute(
                "SELECT project,path,kind,digest,start_line,end_line,body FROM documents "
                "ORDER BY project,path,start_line,end_line,body").fetchall(),
        }
        db.execute("INSERT INTO search_fts(search_fts,rank) VALUES('integrity-check',1)")
    rows["evidence"] = [
        [{k: v for k, v in e.items() if k != "indexed_at"} for e in ask(path, query)["evidence"]]
        for query in ["text:alpha", "text:bravo", "topic:tests", "topic:stack"]]
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-ref", required=True)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--org", action="append", default=[])
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100 or not 1 <= args.workers <= 16:
        parser.error("rounds must be 1..100 and workers 1..16")
    checkout = Path(__file__).resolve().parents[1]

    def git(*values):
        return subprocess.check_output(["git", "-C", str(checkout), *values], text=True).strip()

    base = git("rev-parse", "--verify", "--end-of-options", args.baseline_ref + "^{commit}")
    changed = git("diff", "--name-only", base, "--", "src/subactor_search").splitlines()
    if any(p != "src/subactor_search/indexer.py" for p in changed):
        parser.error("baseline must have identical storage and search dependencies")
    baseline = types.ModuleType("subactor_search.benchmark_baseline")
    baseline.__package__ = "subactor_search"
    exec(compile(git("show", base + ":src/subactor_search/indexer.py"),
                 "<baseline-indexer>", "exec"), baseline.__dict__)
    report = {"schema": "subactor.search/refresh-benchmark/v1", "baseline": base,
              "candidate_head": git("rev-parse", "HEAD"),
              "candidate_indexer_sha256": hashlib.sha256(
                  (checkout / "src/subactor_search/indexer.py").read_bytes()).hexdigest(),
              "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
              "load_start": os.getloadavg() if hasattr(os, "getloadavg") else None,
              "workers": args.workers, "rounds": args.rounds,
              "method": "separate private indexes; warmup; alternating paired calls; projection call counts",
              "fixture": "existing read-only fleet" if args.root else "20 projects, 41 files each",
              "phases": []}
    with tempfile.TemporaryDirectory(prefix="search-refresh-benchmark-") as directory:
        private = Path(directory)
        root = args.root.expanduser().resolve() if args.root else private / "fleet"
        if not args.root:
            for number in range(20):
                repo = root / "bench" / f"widget-{number:02d}"
                repo.mkdir(parents=True)
                (repo / "README.md").write_text("# Benchmark\nalpha tests project\n")
                for file in range(40):
                    (repo / f"file-{file:02d}.py").write_text("# alpha tests documentation\n" * 240)
        variants = [("baseline", baseline), ("candidate", indexer)]
        kwargs = {"organizations": args.org, "workers": args.workers}
        for name, module in variants:
            module.index_fleet(private / (name + ".sqlite"), root, **kwargs)
        phases = ["unchanged"] if args.root else ["unchanged", "one_file_changed"]
        for phase in phases:
            measurements = {name: [] for name, _ in variants}
            parity = True
            for round_number in range(args.rounds):
                if phase == "one_file_changed":
                    (root / "bench/widget-00/README.md").write_text(
                        f"# Benchmark\nbravo changed round {round_number}\n")
                hashes = []
                for name, module in variants[::1 if round_number % 2 == 0 else -1]:
                    db = private / (name + ".sqlite")
                    with patch.object(module, "redact", wraps=module.redact) as redaction, \
                            patch.object(module, "extract_profile", wraps=module.extract_profile) as profile:
                        start = time.perf_counter()
                        result = module.index_fleet(db, root, **kwargs)
                        elapsed = time.perf_counter() - start
                    measurements[name].append({"ms": elapsed * 1000, "redactions": redaction.call_count,
                                               "profiles": profile.call_count, "summary": result})
                    hashes.append(projection_digest(db))
                parity &= hashes[0] == hashes[1]
            medians = {name: statistics.median(row["ms"] for row in runs)
                       for name, runs in measurements.items()}
            report["phases"].append({"phase": phase, "measurements": measurements,
                                     "median_ms": medians, "ratio": medians["baseline"] / medians["candidate"],
                                     "projection_equal": parity})
    report["all_projection_equal"] = all(row["projection_equal"] for row in report["phases"])
    print(json.dumps(report, indent=2))
    return 0 if report["all_projection_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
