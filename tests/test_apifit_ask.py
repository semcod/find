"""The optional topic resolver cannot change project scope or execute commands."""

import pytest

from subactor_search import ask_profile
from subactor_search.query import compile_query, parse_dsl


def test_native_parser_without_extra(monkeypatch):
    monkeypatch.setattr(ask_profile, "_library", lambda: None)
    query = compile_query("pokaż zadania w owner/example", [])
    assert (query.topic, query.kind, query.project) == (
        "tasks",
        "task",
        "owner/example",
    )


def test_dsl_negation_and_scope_before_pilot(monkeypatch):
    monkeypatch.setattr(
        ask_profile, "resolve_topic", lambda text: pytest.fail("unexpected resolution")
    )
    assert compile_query("topic:tests project:owner/example", []).mode == "dsl"
    for text in ("nie pokazuj zadań w owner/example", "show tasks in owner/a owner/b"):
        with pytest.raises(ValueError):
            compile_query(text, [])
    assert compile_query("pokaż zadania w owner/*", []).project == "owner/*"


@pytest.mark.parametrize(
    "operation,argv",
    [
        ("find.delete", ["subactor-search", "ask", "topic:tests"]),
        ("find.tests", ["subactor-search", "index"]),
    ],
)
def test_unexpected_binding_cannot_select_topic(monkeypatch, operation, argv):
    def suggest(*args):
        return {
            "schema": "apifit/ask/v1",
            "executed": False,
            "operation": operation,
            "argv": argv,
        }

    monkeypatch.setattr(ask_profile, "_library", lambda: (suggest, ValueError))
    assert ask_profile.resolve_topic("test") is None


def test_real_ask_pl_en_and_native_dsl(monkeypatch):
    pytest.importorskip("apifit.ask")
    ask, error = ask_profile._library()
    calls = []

    def record(text, profile):
        calls.append(text)
        return ask(text, profile)

    monkeypatch.setattr(ask_profile, "_library", lambda: (record, error))
    for topic, variants in ask_profile.PHRASES.items():
        for phrases in variants:
            for phrase in phrases:
                q = compile_query(f"{phrase} Owner/Repo?", [])
                assert q.mode == "nl"
                assert q.dsl() == parse_dsl(f"topic:{topic} project:Owner/Repo").dsl()
                assert "owner/repo" not in calls[-1].casefold()
    assert "latency" in compile_query("pokaż testy w Owner/Repo latency", []).text
