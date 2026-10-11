"""Tests for hybrid candidate retrieval, deterministic scoring, bounded LLM reranking, and retrieval benchmarking."""
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from urllib.request import urlopen

from subactor_search.__main__ import main, make_server
from subactor_search.intent_index import index_intents
from subactor_search.intent_query import compile_intent
from subactor_search.intent_search import (
    benchmark_intent_retrieval,
    clear_rerank_cache,
    format_toon,
    search_intents,
    validate_rerank_output,
)
from subactor_search.mcp_server import handle_message


class IntentHybridRerankTests(unittest.TestCase):
    def setUp(self):
        clear_rerank_cache()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.root.mkdir(parents=True)
        self.db = Path(self.temp.name) / "index.sqlite"

        # Repo A: capability nl-to-dsl, description "Natural language workflow compiler"
        self.repo_a = self.root / "org" / "project-a"
        self.repo_a.mkdir(parents=True)
        (self.repo_a / "dsl-manifest.json").write_text(
            json.dumps({
                "schema": "wellmanifest.dsl/manifest/v1",
                "id": "project-a",
                "purpose": "Compile natural language into executable workflow DSL",
                "domain": "nlp-to-dsl",
                "semantics": {"effectModel": "controlled-effects"},
            }),
            encoding="utf-8",
        )

        # Repo B: operation catalog with declared contracts
        # op1: compile AST, has declared status, inputs/outputs
        # op2: vectorize png, pure lexical match
        self.repo_b = self.root / "org" / "project-b"
        self.repo_b.mkdir(parents=True)
        op1 = {
            "uri": "proc://org/project-b/transform/v1",
            "desc": "Transform source code AST into documentation schema",
            "status": "declared",
            "effects": ["read"],
            "input_schema": {"type": "object", "properties": {"code": {"type": "string"}}},
            "output_schema": {"type": "string"},
            "digest": "a" * 64,
        }
        op2 = {
            "uri": "proc://org/project-b/vectorize/v1",
            "desc": "Vectorize raster image into SVG canvas",
            "status": "declared",
            "effects": ["read", "write"],
            "input_schema": {"type": "object"},
            "output_schema": {"type": "string"},
            "digest": "b" * 64,
        }
        (self.repo_b / "catalog.json").write_text(json.dumps({"operations": [op1, op2]}), encoding="utf-8")
        (self.repo_b / "search-intents.json").write_text(
            json.dumps({
                "schema": "subactor-search.intent-sources/v1",
                "sources": [{"path": "catalog.json", "format": "nlpbridge-catalog"}],
            }),
            encoding="utf-8",
        )

        index_intents(self.db, self.root)

    def test_ac01_hybrid_candidate_retrieval_and_union_scoring(self):
        # Query combining capability and text
        # Standard query without rerank requires both on the same record -> 0 results
        res_std = search_intents(self.db, "capability:nl-to-dsl text:documentation")
        self.assertEqual(len(res_std["results"]), 0)

        # With rerank: true (hybrid retrieval active), candidates from capability channel (project-a)
        # and lexical channel (project-b transform) are pooled
        res_hybrid = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True)
        self.assertEqual(res_hybrid["status"], "ok")
        self.assertEqual(len(res_hybrid["results"]), 2)

        # Check candidate sources and hybrid score
        for hit in res_hybrid["results"]:
            self.assertIn("candidate_sources", hit)
            self.assertIn("hybrid_score", hit)
            self.assertIsInstance(hit["hybrid_score"], float)
            self.assertGreaterEqual(hit["hybrid_score"], 0.0)
            self.assertLessEqual(hit["hybrid_score"], 1.0)

        # project-a has capability nl-to-dsl
        hit_a = next(h for h in res_hybrid["results"] if h["project"] == "org/project-a")
        self.assertIn("capability", hit_a["candidate_sources"])

        # project-b has lexical match for documentation
        hit_b = next(h for h in res_hybrid["results"] if h["project"] == "org/project-b")
        self.assertIn("lexical", hit_b["candidate_sources"])

    def test_ac01_strict_hard_constraints_enforced_under_hybrid(self):
        # Even with rerank=True, domain filter is a hard constraint that must be strictly satisfied
        res_domain = search_intents(self.db, "capability:nl-to-dsl text:documentation domain:nlp-to-dsl", rerank=True)
        self.assertEqual(len(res_domain["results"]), 1)
        self.assertEqual(res_domain["results"][0]["project"], "org/project-a")

        # Effect filter is also a hard constraint (project-a has controlled-effects, project-b op1 has read)
        res_effect = search_intents(self.db, "capability:nl-to-dsl text:documentation effect:read", rerank=True)
        self.assertEqual(len(res_effect["results"]), 1)
        self.assertEqual(res_effect["results"][0]["project"], "org/project-b")

    def test_ac02_bounded_llm_reranking_execution_and_caching(self):
        call_count = 0

        def mock_reranker(query_str, candidate_payloads, model="local-rerank-v1"):
            nonlocal call_count
            call_count += 1
            # Prefer project-b over project-a
            rankings = []
            for c in candidate_payloads:
                if c["project"] == "org/project-b":
                    rankings.append({"id": c["id"], "score": 0.95, "reason": "Accurate documentation generator"})
                else:
                    rankings.append({"id": c["id"], "score": 0.40, "reason": "General DSL compiler"})
            return {"rankings": rankings}

        # First call: executed
        res1 = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True, rerank_fn=mock_reranker)
        self.assertEqual(call_count, 1)
        self.assertEqual(res1["retrieval"]["rerank"]["status"], "executed")
        self.assertFalse(res1["retrieval"]["rerank"]["cached"])
        self.assertEqual(res1["results"][0]["project"], "org/project-b")
        self.assertEqual(res1["results"][0]["rerank_score"], 0.95)
        self.assertIn("documentation generator", res1["results"][0]["rerank_reason"])

        # Second call: must hit in-memory LRU/digest cache
        res2 = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True, rerank_fn=mock_reranker)
        self.assertEqual(call_count, 1)  # No new call
        self.assertEqual(res2["retrieval"]["rerank"]["status"], "cached")
        self.assertTrue(res2["retrieval"]["rerank"]["cached"])
        self.assertEqual(res2["results"][0]["project"], "org/project-b")
        self.assertEqual(res2["results"][0]["rerank_score"], 0.95)

    def test_ac02_offline_fallback_and_validation_error_fallback(self):
        # 1. Offline fallback (rerank_fn is None)
        res_offline = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True, rerank_fn=None)
        self.assertEqual(res_offline["retrieval"]["rerank"]["status"], "fallback_offline")
        self.assertIn("offline fallback", res_offline["results"][0]["rerank_reason"])

        # 2. Validation error fallback (score out of bounds)
        def bad_score_reranker(query_str, candidate_payloads, model="local-rerank-v1"):
            return [{"id": candidate_payloads[0]["id"], "score": 1.75, "reason": "Out of range"}]

        clear_rerank_cache()
        res_bad_score = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True, rerank_fn=bad_score_reranker)
        self.assertEqual(res_bad_score["retrieval"]["rerank"]["status"], "fallback_validation_error")
        self.assertIn("fallback due to validation error", res_bad_score["results"][0]["rerank_reason"])

        # 3. Validation error fallback (reason too long > 300 chars)
        def bad_reason_reranker(query_str, candidate_payloads, model="local-rerank-v1"):
            return [{"id": candidate_payloads[0]["id"], "score": 0.8, "reason": "X" * 305}]

        clear_rerank_cache()
        res_bad_reason = search_intents(self.db, "capability:nl-to-dsl text:documentation", rerank=True, rerank_fn=bad_reason_reranker)
        self.assertEqual(res_bad_reason["retrieval"]["rerank"]["status"], "fallback_validation_error")

    def test_ac03_benchmark_intent_retrieval_metrics(self):
        scenarios = [
            {
                "query": "capability:nl-to-dsl",
                "expected_projects": ["org/project-a"],
            },
            {
                "query": "text:documentation",
                "expected_projects": ["org/project-b"],
            },
        ]
        bench_res = benchmark_intent_retrieval(self.db, scenarios, k=2)
        self.assertEqual(bench_res["schema"], "subactor.search/retrieval-benchmark/v1")
        self.assertEqual(bench_res["scenario_count"], 2)

        metrics = bench_res["metrics"]
        self.assertIn("mean_precision_at_k", metrics)
        self.assertIn("mean_recall_at_k", metrics)
        self.assertIn("mrr", metrics)
        self.assertIn("p50_latency_ms", metrics)
        self.assertIn("p95_latency_ms", metrics)

        # Both queries should have rank 1 hits
        self.assertEqual(metrics["mrr"], 1.0)
        self.assertEqual(metrics["mean_recall_at_k"], 1.0)
        self.assertGreater(metrics["mean_precision_at_k"], 0.0)

    def test_ac04_toon_output_with_rank_line(self):
        def mock_reranker(query_str, candidate_payloads, model="local-rerank-v1"):
            return [{"id": candidate_payloads[0]["id"], "score": 0.88, "reason": "Primary AST engine"}]

        res = search_intents(self.db, "capability:nl-to-dsl", rerank=True, rerank_fn=mock_reranker)
        toon = format_toon(res)
        self.assertIn("RERANK: status=executed", toon)
        self.assertIn("RANK: score=0.880", toon)
        self.assertIn('reason="Primary AST engine"', toon)

    def test_ac04_cli_intent_rerank_flag(self):
        buf = StringIO()
        with redirect_stdout(buf):
            ret = main(["--db", str(self.db), "intent", "--rerank", "capability:nl-to-dsl text:documentation"])
        self.assertEqual(ret, 0)
        out = buf.getvalue()
        self.assertIn("Reranking: status=fallback_offline", out)
        self.assertIn("Ranking LLM:", out)

        # TOON CLI flag with rerank
        buf_toon = StringIO()
        with redirect_stdout(buf_toon):
            ret2 = main(["--db", str(self.db), "intent", "--rerank", "--toon", "capability:nl-to-dsl"])
        self.assertEqual(ret2, 0)
        out_toon = buf_toon.getvalue()
        self.assertIn("RERANK:", out_toon)
        self.assertIn("RANK:", out_toon)

    def test_ac04_http_endpoint_rerank_parity(self):
        server = make_server(self.db, "127.0.0.1", 0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/intent?q=capability:nl-to-dsl+text:documentation&rerank=true") as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["status"], "ok")
                self.assertIn("rerank", data["retrieval"])
                self.assertEqual(data["retrieval"]["rerank"]["enabled"], True)
                self.assertEqual(len(data["results"]), 2)

            with urlopen(f"http://127.0.0.1:{port}/intent?q=capability:nl-to-dsl&rerank=true&format=toon") as resp:
                raw_text = resp.read().decode("utf-8")
                self.assertIn("RERANK:", raw_text)
                self.assertIn("RANK:", raw_text)
        finally:
            server.shutdown()

    def test_ac04_mcp_tool_rerank_parity(self):
        req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "search_intents",
                "arguments": {
                    "query": "capability:nl-to-dsl text:documentation",
                    "rerank": True,
                },
            },
        }
        res = handle_message(req, self.db)
        structured = res["result"]["structuredContent"]
        self.assertEqual(structured["status"], "ok")
        self.assertIn("rerank", structured["retrieval"])
        self.assertEqual(structured["retrieval"]["rerank"]["enabled"], True)
        self.assertEqual(len(structured["results"]), 2)

        # Invalid rerank type validation
        req_bad = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "search_intents",
                "arguments": {
                    "query": "capability:nl-to-dsl",
                    "rerank": "yes",
                },
            },
        }
        res_bad = handle_message(req_bad, self.db)
        self.assertTrue(res_bad["result"]["isError"])
        self.assertIn("rerank_must_be_boolean", res_bad["result"]["structuredContent"]["message"])
