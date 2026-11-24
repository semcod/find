import json
import os
import subprocess
import sys
from importlib import metadata

import pytest
from find import ask
from subactor_search import autoupdate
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


@pytest.mark.parametrize(("module", "command"), [
    ("find", "python -m find"),
    ("subactor_search", "subactor-search"),
])
def test_subcommand_help_names_the_invocation(module, command):
    result = subprocess.run(
        [sys.executable, "-m", module, "ask", "--help"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "NO_AUTOUPDATE": "1"},
    )
    assert result.stdout.startswith(f"usage: {command} ask ")


@pytest.mark.parametrize(("entry_points", "expected"), [
    (None, "subactor-search"),
    ("[console_scripts]\ndune = dune.__main__:main", "subactor-search"),
    ("[console_scripts]\nsubactor-search = subactor_search.__main__:main", "find"),
])
def test_update_check_uses_the_installed_search_distribution(tmp_path, monkeypatch, entry_points, expected):
    def distribution(name):
        if name != "find" or entry_points is None:
            raise metadata.PackageNotFoundError(name)
        return metadata.PathDistribution(tmp_path)

    if entry_points is not None:
        (tmp_path / "entry_points.txt").write_text(entry_points, encoding="utf-8")
    monkeypatch.setattr(metadata, "distribution", distribution)
    monkeypatch.setattr(metadata, "version", lambda name: "1.0")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("NO_AUTOUPDATE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    checks = []
    monkeypatch.setattr(autoupdate, "_spawn_detached_check", lambda *args: checks.append(args))
    autoupdate.check_for_updates()
    assert checks == [(expected, "1.0", tmp_path / expected / "update_check.json")]
