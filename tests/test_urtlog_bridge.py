"""Tests for optional, fail-open uritime-urtlog bridge in subactor_search."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from subactor_search import decision_adapter
from subactor_search.urtlog_bridge import (
    load_urtlog_candidates,
    maybe_emit_d1_rerank,
    maybe_emit_intent_search,
)


def _has_urtlog() -> bool:
    try:
        importlib.import_module("urtlog")
        return True
    except ImportError:
        return False


def test_bridge_is_noop_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("URTLOG_STATE_DIR", raising=False)
    res_d1 = maybe_emit_d1_rerank(
        query_str="validate governance policy",
        candidate_payloads=[],
        rankings=[],
    )
    assert res_d1["emitted"] is False
    assert res_d1["reason"] == "disabled_or_unavailable"

    res_intent = maybe_emit_intent_search({"status": "ok", "dsl": "cap:validate", "results": []})
    assert res_intent["emitted"] is False
    assert load_urtlog_candidates("validate") == []


def test_bridge_fail_open_when_urtlog_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("URTLOG_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr("subactor_search.urtlog_bridge._load_urtlog_module", lambda: None)

    res = maybe_emit_d1_rerank(
        query_str="focus window",
        candidate_payloads=[{"id": "a", "operation_uri": "willcore://willmux/windows/focus"}],
        rankings=[{"id": "a", "score": 0.9}],
    )
    assert res["emitted"] is False
    assert load_urtlog_candidates("focus") == []


def test_live_urtlog_d1_rerank_intent_and_registry_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    if not _has_urtlog():
        return
    state_dir = tmp_path / "urtlog-state"
    monkeypatch.setenv("URTLOG_STATE_DIR", str(state_dir))

    candidates = [
        {
            "id": "heyasa/willcore::willcore://willmux/windows/window.focus",
            "project": "heyasa/willcore",
            "operation_uri": "willcore://willmux/windows/window.focus",
            "description": "Focus a managed workspace window",
            "capabilities": ["window", "focus"],
        },
        {
            "id": "semcod/diagit::diagit://audit/repo/check",
            "project": "semcod/diagit",
            "operation_uri": "diagit://audit/repo/check",
            "description": "Audit repository diagnostics",
            "capabilities": ["audit", "diagnostics"],
        },
    ]

    # Exercise d1_reranker hook with mocked loopback response
    monkeypatch.setattr(decision_adapter, "_try_import_subllm", lambda: None)
    monkeypatch.setattr(
        decision_adapter,
        "_direct_loopback_decide",
        lambda **kwargs: {
            "model": "d1:2b",
            "answers": {
                "candidate_choice": {
                    "type": "choice",
                    "choice": "heyasa/willcore::willcore://willmux/windows/window.focus",
                    "confidence": 0.94,
                    "probabilities": {
                        "heyasa/willcore::willcore://willmux/windows/window.focus": 0.94,
                        "semcod/diagit::diagit://audit/repo/check": 0.06,
                    },
                }
            }
        },
    )
    rankings = decision_adapter.d1_reranker("focus a window", candidates)
    assert len(rankings) == 2
    assert rankings[0]["score"] == 0.94

    # Exercise intent search bridge projection
    intent_res = maybe_emit_intent_search(
        {
            "status": "ok",
            "dsl": "cap:focus",
            "uri": "search://intent?q=focus",
            "retrieval": {"rerank": {"enabled": True, "status": "executed"}},
            "results": [
                {
                    "project": "heyasa/willcore",
                    "match": {
                        "operation_uri": "willcore://willmux/windows/window.focus",
                        "description": "Focus a managed workspace window",
                        "capabilities": ["window", "focus"],
                    },
                }
            ],
        }
    )
    assert intent_res["emitted"] is True
    assert intent_res["registered_uris"] == 1

    # Verify UnifiedRegistry -> D1 candidate loading roundtrip
    loaded = load_urtlog_candidates("window")
    uris = [c["operation_uri"] for c in loaded]
    assert "willcore://willmux/windows/window.focus" in uris

    # Verify events stored in UrtLogStore
    urtlog_mod = importlib.import_module("urtlog")
    with urtlog_mod.UrtClient(state_dir, source="subactor-search", repository="semcod/search") as client:
        ctx = urtlog_mod.AccessContext(
            "heyasa",
            roles=frozenset({"assistant"}),
            groups=frozenset({"ops"}),
            max_sensitivity="internal",
        )
        d1_rows = client.store.query(ctx, source="subactor-search", op_prefix="op/search/subactor/d1/")
        intent_rows = client.store.query(ctx, source="subactor-search", op_prefix="op/search/subactor/intent/")
    assert len(d1_rows) >= 1
    assert len(intent_rows) >= 1
    assert d1_rows[0]["repository"] == "semcod/search"


def test_load_urtlog_candidates_filters_observed_and_expired(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    if not _has_urtlog():
        return
    state_dir = tmp_path / "urtlog-filter"
    monkeypatch.setenv("URTLOG_STATE_DIR", str(state_dir))
    urtlog_mod = importlib.import_module("urtlog")

    with urtlog_mod.UrtClient(state_dir, source="subactor-search", repository="semcod/search") as client:
        client.registry.upsert(
            urtlog_mod.RegistryEntry(
                entry_id="heyasa:valid:op",
                kind="uri",
                address="willcore://willmux/windows/valid.op",
                owner="heyasa/willcore",
                system="willcore",
                description="Valid window operation",
                triggers=("window",),
            )
        )
        client.registry.upsert(
            urtlog_mod.RegistryEntry(
                entry_id="observed:heyasa:passive",
                kind="uri",
                address="willcore://willmux/windows/observed.op",
                owner="heyasa/willcore",
                system="willcore",
                description="Observed passive window operation",
                triggers=("window",),
            )
        )
        client.registry.upsert(
            urtlog_mod.RegistryEntry(
                entry_id="heyasa:expired:op",
                kind="uri",
                address="willcore://willmux/windows/expired.op",
                owner="heyasa/willcore",
                system="willcore",
                description="Expired window operation",
                triggers=("window",),
                expires_at="2000-01-01T00:00:00Z",
            )
        )

    loaded = load_urtlog_candidates("window")
    assert [c["operation_uri"] for c in loaded] == ["willcore://willmux/windows/valid.op"]
