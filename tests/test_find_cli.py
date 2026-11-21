import json
import os
import subprocess
import sys

from find import ask
from subactor_search.indexer import index_fleet


def test_find_cli_returns_the_same_evidence_as_the_library(tmp_path):
    root = tmp_path / "fleet"
    repo = root / "example" / "meter"
    repo.mkdir(parents=True)
    (repo / "README.md").write_text("Measure the latency of jobs.\n", encoding="utf-8")
    db = tmp_path / "state" / "index.sqlite"
    index_fleet(db, root)
    query = "project:example/meter text:latency"
    result = subprocess.run(
        [sys.executable, "-m", "find", "--db", str(db), "ask", query, "--json"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "NO_AUTOUPDATE": "1"},
    )
    answer = json.loads(result.stdout)
    assert answer["status"] == "ok"
    assert answer["evidence"][0]["project"] == "example/meter"
    assert answer["evidence"] == ask(db, query)["evidence"]
