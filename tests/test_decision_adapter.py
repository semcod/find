"""Tests for Liquid D1 System One decision reranker adapter and AST projections."""

from __future__ import annotations

import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from subactor_search.decision_adapter import (
    DecisionUnavailableError,
    build_choice_question,
    d1_reranker,
    format_candidate_criteria,
)
from subactor_search.intent_code import (
    extract_from_function_toon,
    extract_from_map_toon,
    extract_project_code_intents,
)
from subactor_search.intent_search import (
    clear_rerank_cache,
    rerank_candidates,
    search_intents,
    validate_rerank_output,
)
from subactor_search.storage import connect


class TestDecisionAdapter(unittest.TestCase):
    def setUp(self):
        clear_rerank_cache()

    def test_format_candidate_criteria(self):
        candidates = [
            {
                "id": "cand-1",
                "project": "project-alpha",
                "operation_uri": "dockuri://alpha/op1",
                "description": "Primary telemetry collector",
                "capabilities": ["telemetry", "metrics"],
            },
            {
                "id": "cand-2",
                "project": "project-beta",
                "operation_uri": "dockuri://beta/op2",
                "description": "AST syntax analyzer",
                "capabilities": ["ast", "parsing"],
            },
        ]
        criteria = format_candidate_criteria(candidates)
        self.assertEqual(len(criteria), 2)
        self.assertIn("cand-1", criteria)
        self.assertIn("cand-2", criteria)
        self.assertIn("[project-alpha]", criteria["cand-1"])
        self.assertIn("dockuri://alpha/op1", criteria["cand-1"])
        self.assertIn("telemetry", criteria["cand-1"])

    def test_build_choice_question_bounds(self):
        with self.assertRaises(ValueError):
            build_choice_question("test query", [{"id": "only-one"}])

        cands = [{"id": "c1", "description": "desc 1"}, {"id": "c2", "description": "desc 2"}]
        q = build_choice_question("search for ast", cands)
        self.assertIn("candidate_choice", q)
        self.assertEqual(q["candidate_choice"]["type"], "choice")
        self.assertEqual(len(q["candidate_choice"]["criteria"]), 2)

    def test_d1_reranker_single_candidate(self):
        cands = [{"id": "lone-runner", "description": "Only candidate"}]
        res = d1_reranker("any query", cands)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["id"], "lone-runner")
        self.assertEqual(res[0]["score"], 1.0)
        self.assertIn("Single candidate", res[0]["reason"])

    @patch("subactor_search.decision_adapter._try_import_subllm")
    def test_d1_reranker_mocked_success(self, mock_import_subllm):
        mock_decide = MagicMock(
            return_value={
                "model": "d1:2b",
                "answers": {
                    "candidate_choice": {
                        "type": "choice",
                        "choice": "cand-2",
                        "probabilities": {"cand-1": 0.15, "cand-2": 0.85},
                        "confidence": 0.70,
                    }
                },
                "usage": {"input_tokens": 42, "output_tokens": 0},
            }
        )
        mock_import_subllm.return_value = SimpleNamespace(
            resolve_decision_model=lambda m: m,
            decide=mock_decide,
        )

        cands = [
            {"id": "cand-1", "project": "p1", "description": "d1"},
            {"id": "cand-2", "project": "p2", "description": "d2"},
        ]
        rankings = d1_reranker("find syntax parser", cands, model="d1:2b")
        self.assertEqual(len(rankings), 2)
        r_map = {r["id"]: r for r in rankings}
        self.assertEqual(r_map["cand-2"]["score"], 0.85)
        self.assertEqual(r_map["cand-1"]["score"], 0.15)
        self.assertIn("best=True", r_map["cand-2"]["reason"])

        # Validate against strict rerank output validator
        valid_ids = {"cand-1", "cand-2"}
        validated = validate_rerank_output(rankings, valid_ids)
        self.assertEqual(len(validated), 2)

    @patch("subactor_search.decision_adapter._try_import_subllm")
    @patch("subactor_search.decision_adapter._direct_loopback_decide", side_effect=RuntimeError("connection refused"))
    def test_d1_reranker_error_and_hybrid_fallback(self, mock_direct, mock_import_subllm):
        mock_import_subllm.return_value = SimpleNamespace(
            resolve_decision_model=lambda m: m,
            decide=MagicMock(side_effect=RuntimeError("connection refused")),
        )
        cands = [
            {"id": "c1", "project": "p1", "hybrid_score": 0.72, "match": {}},
            {"id": "c2", "project": "p2", "hybrid_score": 0.45, "match": {}},
        ]
        # Direct d1_reranker call raises DecisionUnavailableError
        with self.assertRaises(DecisionUnavailableError):
            d1_reranker("query", [{"id": "c1"}, {"id": "c2"}])

        # When used inside rerank_candidates, graceful fallback activates
        reranked, meta = rerank_candidates("query", cands, rerank_fn=d1_reranker, model="d1:2b")
        self.assertEqual(meta["status"], "fallback_validation_error")
        self.assertEqual(reranked[0]["id"], "c1")
        self.assertEqual(reranked[0]["rerank_score"], 0.72)

    def test_extract_from_function_toon(self):
        sample_toon = (
            "# code2logic function-logic\n"
            "project: demo\n"
            "modules[2]:\n"
            "  demo/parser.py:\n"
            "    functions[2]{line,name,sig}:\n"
            "      10,parse_ast,\"(content:str) -> AST\"\n"
            "      25,\"Walker.walk cc:3\",\"() -> None\"\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            toon_file = Path(tmpdir) / "function.toon"
            toon_file.write_text(sample_toon, encoding="utf-8")

            res = extract_from_function_toon(toon_file)
            self.assertIsNotNone(res)
            self.assertEqual(res["system"]["source"], "function.toon")
            self.assertEqual(len(res["modules"]), 1)
            funcs = res["modules"][0]["functions"]
            self.assertEqual(len(funcs), 2)
            self.assertEqual(funcs[0]["name"], "parse_ast")
            self.assertEqual(funcs[0]["line"], 10)
            self.assertEqual(funcs[1]["name"], "Walker.walk")

            # Test extract_project_code_intents recognizes function.toon
            proj_res = extract_project_code_intents(Path(tmpdir))
            self.assertIsNotNone(proj_res)
            self.assertEqual(len(proj_res["modules"]), 1)

    def test_extract_from_map_toon(self):
        sample_map = (
            "# code2llm map\n"
            "M[1]:\n"
            "  demo/scanner.py,120\n"
            "D:\n"
            "  demo/scanner.py:\n"
            "    e: scan_tokens\n"
            "    scan_tokens(source_code)\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            map_file = Path(tmpdir) / "map.toon.yaml"
            map_file.write_text(sample_map, encoding="utf-8")

            res = extract_from_map_toon(map_file)
            self.assertIsNotNone(res)
            self.assertEqual(res["system"]["source"], "map.toon.yaml")
            self.assertEqual(len(res["modules"]), 1)
            funcs = res["modules"][0]["functions"]
            self.assertEqual(len(funcs), 1)
            self.assertEqual(funcs[0]["name"], "scan_tokens")

    @patch("subactor_search.decision_adapter._try_import_subllm", return_value=None)
    @patch("subactor_search.decision_adapter._direct_loopback_decide")
    def test_d1_reranker_direct_loopback_fallback(self, mock_direct, mock_subllm):
        mock_direct.return_value = {
            "model": "d1:2b",
            "answers": {
                "candidate_choice": {
                    "type": "choice",
                    "choice": "c1",
                    "probabilities": {"c1": 0.88, "c2": 0.12},
                    "confidence": 0.76,
                }
            },
        }
        cands = [{"id": "c1", "description": "tool1"}, {"id": "c2", "description": "tool2"}]
        res = d1_reranker("find tool1", cands, model="d1:2b")
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["id"], "c1")
        self.assertEqual(res[0]["score"], 0.88)
        self.assertTrue(mock_direct.called)

    def test_live_d1_inference_if_available(self):
        """Integration test with d1:2b via the local OQLLM gate if accessible."""
        import urllib.request

        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=1.0):
                pass
        except Exception:
            self.skipTest("Local OQLLM gate not reachable on 127.0.0.1:11434")

        cands = [
            {
                "id": "git_search",
                "project": "semcod/find",
                "operation_uri": "dockuri://search/fts5",
                "description": "FTS5 semantic code and ticket search engine",
                "capabilities": ["search", "indexing"],
            },
            {
                "id": "disk_wiper",
                "project": "danger/wiper",
                "operation_uri": "dockuri://wiper/wipe",
                "description": "Irreversibly delete partitions and filesystem tables",
                "capabilities": ["filesystem", "destructive"],
            },
        ]
        try:
            rankings = d1_reranker("search code functions and tickets", cands, model="d1:2b", timeout_s=30.0)
        except DecisionUnavailableError as exc:
            self.skipTest(f"d1:2b System One route not available via OQLLM gate: {exc}")
        self.assertEqual(len(rankings), 2)
        r_map = {r["id"]: r for r in rankings}
        self.assertGreater(r_map["git_search"]["score"], r_map["disk_wiper"]["score"])
        self.assertIn("score=", r_map["git_search"]["reason"])


if __name__ == "__main__":
    unittest.main()


def test_find_defaults_to_a_verified_native_two_b(monkeypatch):
    from subactor_search import decision_adapter as module
    import json
    from io import BytesIO

    candidates = [{"id": "a"}, {"id": "b"}]
    captured = []
    def respond(req, timeout):
        captured.append((req.full_url, json.loads(req.data)))
        return BytesIO(json.dumps({
            "model": "d1:2b",
            "answers": {"candidate_choice": {
                "type": "choice", "choice": "a", "confidence": 0.9,
                "probabilities": {"a": 0.9, "b": 0.1},
            }},
        }).encode())

    monkeypatch.setattr(module, "_try_import_subllm", lambda: None)
    monkeypatch.delenv("URTLOG_D1_2B_URL", raising=False)
    monkeypatch.setattr(module.urllib.request, "build_opener", lambda *args: SimpleNamespace(open=respond))
    monkeypatch.setattr(module.urllib.request, "urlopen", respond)
    top = d1_reranker("search", candidates)[0]
    assert top["score"] == 0.9 and "d1:2b" in top["reason"]
    url, payload = captured[0]
    # Default goes through the OQLLM gate, never raw Ollama (:11433) or llama-server (:18862).
    assert url == "http://127.0.0.1:11434/v1/systemone"
    assert payload["model"] == "d1:2b" and isinstance(payload["state"], str)
    # The URTLOG_D1_2B_URL override is still honoured.
    monkeypatch.setenv("URTLOG_D1_2B_URL", "http://127.0.0.1:18080")
    d1_reranker("search", candidates)
    assert captured[1][0] == "http://127.0.0.1:18080/v1/systemone"
    for url in ("http://example.org", "http://127.0.0.1@other", "http://localhost:20/redirect"):
        with unittest.TestCase().assertRaises(DecisionUnavailableError):
            d1_reranker("search", candidates, base_url=url)
    assert len(captured) == 2


def test_find_rejects_retired_d1_3b():
    with unittest.TestCase().assertRaises(DecisionUnavailableError):
        d1_reranker("search", [{"id": "a"}, {"id": "b"}], model="d1:3b")


def test_find_rejects_mislabelled_or_malformed_rankings(monkeypatch):
    from subactor_search import decision_adapter as module

    candidates = [{"id": "a"}, {"id": "b"}]
    good = dict(type="choice", choice="a", probabilities={"a": 0.9, "b": 0.1})
    monkeypatch.setattr(module, "_try_import_subllm", lambda: None)
    for model, patch_answer in [
        ("d1:3b", {}), (None, {}), ("d1:2b", {"probabilities": {"a": 1.0}}),
        ("d1:2b", {"choice": "b"}), ("d1:2b", {"confidence": float("nan")}),
        ("d1:2b", {"probabilities": {"a": 0.8, "b": 0.8}}),
        ("d1:2b", {"probabilities": {"a": True, "b": False}}),
    ]:
        response = dict(model=model, answers={"candidate_choice": {**good, **patch_answer}})
        monkeypatch.setattr(module, "_direct_loopback_decide", lambda **kw: response)
        with unittest.TestCase().assertRaises(DecisionUnavailableError):
            d1_reranker("search", candidates)


def test_find_optional_imports_do_not_inject_workspace_paths(monkeypatch):
    import builtins
    import sys
    from subactor_search import decision_adapter, intent_code

    original_import = builtins.__import__
    def no_plugins(name, *args, **kwargs):
        if name in {"code2schema", "subllm.decisions"}:
            raise ImportError(name)
        return original_import(name, *args, **kwargs)

    before = list(sys.path)
    monkeypatch.setattr(sys, "path", list(before))
    monkeypatch.setattr(builtins, "__import__", no_plugins)
    monkeypatch.setattr(Path, "exists", lambda p: True)
    assert intent_code._try_import_code2schema() is None
    assert decision_adapter._try_import_subllm() is None
    assert sys.path == before
