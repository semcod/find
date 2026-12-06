import io
import json
import tempfile
import unittest
from pathlib import Path

from subactor_search.indexer import index_fleet
from subactor_search.intent_index import index_intents
from subactor_search.mcp_server import MAX_MESSAGE_BYTES, run_stdio


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name) / "fleet"
        repo = root / "alpha" / "widget"
        repo.mkdir(parents=True)
        (repo / "README.md").write_text(
            "# Widget\n\nA project for MCP search.\n", encoding="utf-8"
        )
        (repo / "dsl-manifest.json").write_text(
            json.dumps({
                "schema": "wellmanifest.dsl/manifest/v1",
                "id": "widget",
                "purpose": "Compile natural language into executable DSL processes for MCP search",
                "domain": "widget-tools",
                "semantics": {"effectModel": "pure"},
            }),
            encoding="utf-8",
        )
        self.db = Path(self.temp.name) / "private" / "index.sqlite"
        index_fleet(self.db, root)
        index_intents(self.db, root)

    def call(self, *messages):
        incoming = b"".join(
            json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n"
            for message in messages
        )
        output = io.BytesIO()
        self.assertEqual(run_stdio(self.db, io.BytesIO(incoming), output), 0)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_initialize_lists_tools_and_calls_return_structured_citations(self):
        responses = self.call(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05"},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "search_projects",
                    "arguments": {"query": "project:alpha/widget text:MCP"},
                },
            },
        )
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(
            {tool["name"] for tool in responses[1]["result"]["tools"]},
            {"search_projects", "list_projects", "index_status", "search_intents", "intent_schema", "find_toolchain", "validate_pipeline_plan", "simulate_pipeline_execution", "diagnose_pipeline_gap", "check_outdated_dependencies", "extract_code_intents", "similar_projects"},
        )
        result = responses[2]["result"]
        self.assertFalse(result.get("isError", False))
        self.assertEqual(result["structuredContent"]["status"], "ok")
        self.assertEqual(result["structuredContent"]["evidence"][0]["project"], "alpha/widget")

    def test_list_and_status_are_read_only_and_batch_responses_are_supported(self):
        before = self.db.read_bytes()
        responses = self.call(
            [
                {
                    "jsonrpc": "2.0",
                    "id": "list",
                    "method": "tools/call",
                    "params": {"name": "list_projects", "arguments": {"limit": 1}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": "status",
                    "method": "tools/call",
                    "params": {"name": "index_status", "arguments": {}},
                },
            ]
        )
        self.assertEqual(responses[0]["result"]["structuredContent"]["projects"][0]["id"], "alpha/widget")
        self.assertEqual(responses[1]["result"]["structuredContent"]["projects"], 1)
        self.assertEqual(self.db.read_bytes(), before)

    def test_tool_errors_are_structured_and_protocol_errors_are_distinct(self):
        responses = self.call(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "search_projects", "arguments": {"query": ""}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "missing", "arguments": {}},
            },
            {"jsonrpc": "2.0", "id": 3, "method": "unknown"},
        )
        self.assertTrue(responses[0]["result"]["isError"])
        self.assertEqual(responses[0]["result"]["structuredContent"]["error"], "invalid_tool_arguments")
        self.assertEqual(responses[1]["error"]["code"], -32602)
        self.assertEqual(responses[2]["error"]["code"], -32601)

    def test_parse_and_message_size_errors_do_not_crash_server(self):
        output = io.BytesIO()
        incoming = b"not-json\n" + b"x" * (MAX_MESSAGE_BYTES + 1) + b"\n"
        self.assertEqual(run_stdio(self.db, io.BytesIO(incoming), output), 0)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertEqual(responses[1]["error"]["message"], "message_too_large")

    def test_diagnose_pipeline_gap_tool(self):
        responses = self.call(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "diagnose_pipeline_gap",
                    "arguments": {"input": "source-code", "output": "nonexistent-target"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "diagnose_pipeline_gap",
                    "arguments": {"input": "source-code", "output": "nonexistent-target", "format": "toon"},
                },
            },
        )
        res_json = responses[0]["result"]["structuredContent"]
        self.assertEqual(res_json["schema"], "subactor.pipeline/gap-diagnosis/v1")
        self.assertEqual(res_json["status"], "gap_detected")

        res_toon = responses[1]["result"]["content"][0]["text"]
        self.assertIn("GAP_DIAGNOSIS:", res_toon)

    def test_search_intents_and_search_projects_with_limit(self):
        responses = self.call(
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "search_intents",
                    "arguments": {"query": "capability:nl-to-dsl", "limit": 1},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "search_projects",
                    "arguments": {"query": "project:*", "limit": 1},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": "search_intents",
                    "arguments": {"query": "capability:nl-to-dsl", "limit": 0},
                },
            },
        )
        res_intent = responses[0]["result"]["structuredContent"]
        self.assertEqual(len(res_intent["results"]), 1)
        self.assertEqual(res_intent["query"]["limit"], 1)

        res_projects = responses[1]["result"]["structuredContent"]
        self.assertEqual(len(res_projects["evidence"]), 1)
        self.assertEqual(res_projects["query"]["limit"], 1)

        self.assertTrue(responses[2]["result"]["isError"])
        self.assertEqual(responses[2]["result"]["structuredContent"]["error"], "invalid_tool_arguments")

    def test_extract_code_intents_tool(self):
        py_file = Path(self.temp.name) / "fleet" / "alpha" / "widget" / "runner.py"
        py_file.write_text(
            'def get_widget_info() -> dict:\n'
            '    """Returns widget info dictionary."""\n'
            '    return {"name": "widget"}\n\n'
            'def save_widget_data(data: str) -> None:\n'
            '    """Persist widget data to storage."""\n'
            '    open("/tmp/w", "w").write(data)\n',
            encoding="utf-8",
        )
        responses = self.call(
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file)},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file), "format": "toon"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 32,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": "/nonexistent/path/that/does/not/exist"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 33,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file), "role": "query"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 34,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file), "role": "command"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 35,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file), "role": "orchestrator"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 36,
                "method": "tools/call",
                "params": {
                    "name": "extract_code_intents",
                    "arguments": {"path": str(py_file), "role": "invalid_role"},
                },
            },
        )
        res_json = responses[0]["result"]["structuredContent"]
        self.assertEqual(res_json["schema"], "subactor.search/code-intents/v1")
        self.assertEqual(res_json["records_count"], 2)
        symbols = [r["target"]["symbol"] for r in res_json["records"]]
        self.assertIn("get_widget_info", symbols)
        self.assertIn("save_widget_data", symbols)

        res_toon = responses[1]["result"]["content"][0]["text"]
        self.assertIn("# toon: subactor.search/code-intents/v1", res_toon)
        self.assertIn("get_widget_info", res_toon)

        self.assertTrue(responses[2]["result"]["isError"])
        self.assertEqual(responses[2]["result"]["structuredContent"]["error"], "invalid_tool_arguments")

        # Response 33: role="query" matches get_widget_info
        res_query = responses[3]["result"]["structuredContent"]
        self.assertEqual(res_query["records_count"], 1)
        self.assertEqual(res_query["role_filter"], "query")
        self.assertEqual(res_query["records"][0]["target"]["symbol"], "get_widget_info")

        # Response 34: role="command" matches save_widget_data
        res_cmd = responses[4]["result"]["structuredContent"]
        self.assertEqual(res_cmd["records_count"], 1)
        self.assertEqual(res_cmd["role_filter"], "command")
        self.assertEqual(res_cmd["records"][0]["target"]["symbol"], "save_widget_data")

        # Response 35: role="orchestrator" produces 0 records
        res_orch = responses[5]["result"]["structuredContent"]
        self.assertEqual(res_orch["records_count"], 0)
        self.assertEqual(res_orch["role_filter"], "orchestrator")

        # Response 36: invalid role returns error
        self.assertTrue(responses[6]["result"]["isError"])
        self.assertEqual(responses[6]["result"]["structuredContent"]["error"], "invalid_tool_arguments")


if __name__ == "__main__":
    unittest.main()
