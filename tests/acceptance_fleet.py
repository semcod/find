"""Opt-in acceptance against the local fleet; never part of isolated unit tests.

Run after indexing: PYTHONPATH=src python3 tests/acceptance_fleet.py
Expected task sources were observed on 2026-09-09, not inferred runtime state.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from subactor_search.__main__ import make_server
from subactor_search.storage import default_db


CASES = [
    ("Jakie aktualne zadania ma subactor/platform?", "project/ticket-403/README.md"),
    ('project:subactor/platform kind:task text:"uvicorn workers"', "project/ticket-403/README.md"),
    ("Jakie aktualne zadania ma subactor/validator-agent?", "project/ticket-386/README.md"),
    ('project:subactor/validator-agent kind:task text:"documentation gate"', "project/ticket-386/README.md"),
    ("Jak uruchomić semcod/todocs?", "README.md"),
    ("project:acceptance-missing-organization/nonexistent text:uvicorn", None),
]


def validate(result, expected, elapsed_ms):
    if elapsed_ms >= 15000:
        raise AssertionError("Query exceeded 15 seconds")
    if expected is None:
        if result["status"] != "no_evidence" or result["evidence"]:
            raise AssertionError("Missing project borrowed evidence")
        return []
    hits = [e for e in result["evidence"] if e["path"] == expected]
    if result["status"] != "ok" or not hits:
        raise AssertionError("Expected source absent: " + expected)
    for hit in hits:
        raw = Path(hit["local_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != hit["sha256"]:
            raise AssertionError("Source changed after indexing: " + hit["local_path"])
        if not 1 <= hit["line_start"] <= hit["line_end"] <= len(raw.decode().splitlines()):
            raise AssertionError("Citation lines outside source")
    return [{k: h[k] for k in ("project", "path", "sha256", "line_start", "line_end")} for h in hits]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_db())
    args = parser.parse_args()
    server = make_server(args.db, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    receipts = []
    try:
        for query, expected in CASES:
            for transport in ("cli", "http"):
                started = time.perf_counter()
                if transport == "cli":
                    process = subprocess.run([sys.executable, "-m", "subactor_search", "--db", str(args.db),
                                              "ask", query, "--json"], capture_output=True, text=True, timeout=15)
                    if process.returncode:
                        raise AssertionError("CLI failed: " + process.stderr[:300])
                    result = json.loads(process.stdout)
                else:
                    url = f"http://127.0.0.1:{server.server_port}/search?" + urllib.parse.urlencode({"q": query})
                    with urllib.request.urlopen(url, timeout=15) as response:
                        result = json.load(response)
                elapsed = round((time.perf_counter() - started) * 1000, 3)
                hits = validate(result, expected, elapsed)
                receipts.append({"query": query, "transport": transport, "status": result["status"],
                                 "elapsed_ms": elapsed, "dsl": result["dsl"], "verified_sources": hits})
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    print(json.dumps({"schema": "subactor.search/acceptance/v1", "passed": len(receipts),
                      "max_ms": max(r["elapsed_ms"] for r in receipts), "cases": receipts}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
