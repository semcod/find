"""Preserve CLI exit codes and document routing across helper extraction."""

import json

import pytest

from subactor_search import __main__ as cli
from subactor_search import autoupdate
from subactor_search.intent_adapters import adapt


@pytest.mark.parametrize("skip, expected", [(False, 1), (True, 0)])
def test_partial_index_failure(monkeypatch, capsys, tmp_path, skip, expected):
    monkeypatch.setattr(autoupdate, "check_for_updates", lambda: None)
    monkeypatch.setattr(cli, "index_fleet", lambda *args: {"failed": 0})
    monkeypatch.setattr(cli, "index_intents", lambda *args: {"failed": 1})
    args = ["--db", str(tmp_path / "test.db"), "index"]
    if skip:
        args.append("--skip-intents")
    assert cli.main(args) == expected
    result = json.loads(capsys.readouterr().out)
    assert result == ({"failed": 0} if skip else {"failed": 0, "intents": {"failed": 1}})


def test_manifest_path_takes_precedence_over_embedded_schema():
    body = json.dumps({"schema": "intract.scan/v1", "records": [None, None]})
    doc = {"path": "nested/dsl-manifest.json", "body": body, "digest": "a" * 64}
    assert adapt(doc) == ([], [], ["nested/dsl-manifest.json:unsupported_manifest_schema"])
    assert adapt(dict(doc, path="scan.json")) == ([], [], ["scan.json:invalid_intract_row"])
