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
from subactor_search.intent_search import format_toon, search_intents
from subactor_search.mcp_server import handle_message
from subactor_search.storage import connect


class IntentMatchingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.repo = self.root / "org" / "project-a"
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / "index.sqlite"

        # project-a: vocabulary-inferred capabilities and inputs/outputs
        manifest = {
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "project-a",
            "purpose": "Compile natural language into executable workflow DSL",
            "domain": "nlp-to-dsl",
            "semantics": {"effectModel": "controlled-effects"},
        }
        (self.repo / "dsl-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        # project-b: explicit declared inputs and outputs in operation catalog
        self.repo_b = self.root / "org" / "project-b"
        self.repo_b.mkdir(parents=True)
        catalog_path = self.repo_b / "contracts" / "catalog.json"
        catalog_path.parent.mkdir(parents=True)
        operation = {
            "uri": "proc://org/project-b/transform/v1",
            "desc": "Transform source code AST into documentation schema",
            "status": "declared",
            "effects": ["read"],
            "input_schema": {"type": "object", "properties": {"code": {"type": "string"}}},
            "output_schema": {"type": "string"},
            "digest": "a" * 64,
        }
        catalog_path.write_text(json.dumps({"operations": [operation]}), encoding="utf-8")
        (self.repo_b / "search-intents.json").write_text(
            json.dumps({
                "schema": "subactor-search.intent-sources/v1",
                "sources": [{"path": "contracts/catalog.json", "format": "nlpbridge-catalog"}]
            }),
            encoding="utf-8",
        )

        index_intents(self.db, self.root)

    def test_match_explanation_structure_and_modes(self):
        res = search_intents(self.db, "capability:nl-to-dsl input:natural-language")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(len(res["results"]), 1)
        hit = res["results"][0]
        self.assertIn("match_explanation", hit)
        expl = hit["match_explanation"]

        self.assertIn("nl-to-dsl", expl["matched_capabilities"])
        self.assertEqual(expl["io"]["input"]["mode"], "inferred")
        self.assertIn("natural-language", expl["io"]["input"]["matched"])
        self.assertFalse(expl["io"]["is_strictly_declared"])
        self.assertTrue(expl["io"]["is_inferred"])
        self.assertIn("source_hash", expl)
        self.assertIn("summary", expl)
        self.assertIn("inferred", expl["summary"])

    def test_declared_vs_inferred_discrimination_and_negative_matching(self):
        # Query project-a (inferred) with io:declared must return 0 results
        res_declared = search_intents(self.db, "project:org/project-a input:natural-language io:declared")
        self.assertEqual(res_declared["results"], [])
        self.assertEqual(res_declared["query_coverage"]["total_hits"], 0)

        # Query project-a with io:inferred must return 1 result
        res_inferred = search_intents(self.db, "project:org/project-a input:natural-language io:inferred")
        self.assertEqual(len(res_inferred["results"]), 1)
        self.assertEqual(res_inferred["results"][0]["match_explanation"]["io"]["input"]["mode"], "inferred")

        # Query project-b (declared) with io:declared must return 1 result with strictly declared matching
        res_b = search_intents(self.db, "project:org/project-b input:object output:string io:declared")
        self.assertEqual(len(res_b["results"]), 1)
        hit_b = res_b["results"][0]
        expl_b = hit_b["match_explanation"]
        self.assertEqual(expl_b["io"]["input"]["mode"], "declared")
        self.assertEqual(expl_b["io"]["output"]["mode"], "declared")
        self.assertTrue(expl_b["io"]["is_strictly_declared"])
        self.assertFalse(expl_b["io"]["is_inferred"])

    def test_query_coverage_metadata(self):
        res = search_intents(self.db, "capability:nl-to-dsl input:natural-language io:inferred")
        cov = res.get("query_coverage")
        self.assertIsNotNone(cov)
        self.assertEqual(cov["total_hits"], 1)
        self.assertEqual(cov["declared_io_hits"], 0)
        self.assertEqual(cov["inferred_io_hits"], 1)
        self.assertFalse(cov["runtime_verified"])
        self.assertIn("staleness_detected", cov)

        res2 = search_intents(self.db, "project:org/project-b input:object io:declared")
        cov2 = res2.get("query_coverage")
        self.assertIsNotNone(cov2)
        self.assertEqual(cov2["total_hits"], 1)
        self.assertEqual(cov2["declared_io_hits"], 1)
        self.assertEqual(cov2["inferred_io_hits"], 0)

    def test_format_toon_includes_coverage_and_match_explanations(self):
        res = search_intents(self.db, "capability:nl-to-dsl input:natural-language")
        toon = format_toon(res)
        self.assertIn("COV: declared=", toon)
        self.assertIn("IO: in=inferred", toon)
        self.assertIn("M: Matched", toon)

    def test_cli_intent_io_flag_and_match_output(self):
        buf = StringIO()
        with redirect_stdout(buf):
            ret = main(["--db", str(self.db), "intent", "--io", "declared", "project:org/project-a input:natural-language"])
        self.assertEqual(ret, 0)
        self.assertIn("Pokrycie: 0 wyników", buf.getvalue())

        buf2 = StringIO()
        with redirect_stdout(buf2):
            ret = main(["--db", str(self.db), "intent", "--io", "declared", "project:org/project-b input:object"])
        self.assertEqual(ret, 0)
        out2 = buf2.getvalue()
        self.assertIn("Pokrycie: 1 wyników", out2)
        self.assertIn("Dopasowanie:", out2)

        buf3 = StringIO()
        with redirect_stdout(buf3):
            ret = main(["--db", str(self.db), "intent", "--toon", "project:org/project-b input:object"])
        self.assertEqual(ret, 0)
        self.assertIn("COV: declared=1/1", buf3.getvalue())

    def test_http_endpoint_io_parity(self):
        server = make_server(self.db, "127.0.0.1", 0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever)
        thread.daemon = True
        thread.start()
        try:
            # Test io=declared via query param
            with urlopen(f"http://127.0.0.1:{port}/intent?q=project:org/project-a+input:natural-language&io=declared") as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["status"], "no_evidence")
                self.assertEqual(len(data["results"]), 0)

            # Test io=inferred via query param
            with urlopen(f"http://127.0.0.1:{port}/intent?q=project:org/project-a+input:natural-language&io=inferred") as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["status"], "ok")
                self.assertEqual(len(data["results"]), 1)
                self.assertEqual(data["results"][0]["match_explanation"]["io"]["input"]["mode"], "inferred")

            # Test TOON formatting over HTTP
            with urlopen(f"http://127.0.0.1:{port}/intent?q=project:org/project-b+input:object&format=toon") as resp:
                raw_text = resp.read().decode("utf-8")
                self.assertIn("# toon: subactor.search/intent-result/v1", raw_text)
                self.assertIn("COV:", raw_text)
        finally:
            server.shutdown()

    def test_mcp_tool_io_parity(self):
        # Call search_intents with io="declared" for inferred project
        req_declared = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "search_intents",
                "arguments": {
                    "query": "project:org/project-a input:natural-language",
                    "io": "declared",
                },
            },
        }
        res_decl = handle_message(req_declared, self.db)
        structured_decl = res_decl["result"]["structuredContent"]
        self.assertEqual(len(structured_decl["results"]), 0)

        # Call search_intents with io="inferred"
        req_inferred = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "search_intents",
                "arguments": {
                    "query": "project:org/project-a input:natural-language",
                    "io": "inferred",
                },
            },
        }
        res_inf = handle_message(req_inferred, self.db)
        structured_inf = res_inf["result"]["structuredContent"]
        self.assertEqual(len(structured_inf["results"]), 1)
        self.assertEqual(structured_inf["results"][0]["match_explanation"]["io"]["input"]["mode"], "inferred")
