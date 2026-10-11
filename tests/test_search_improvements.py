import tempfile
import unittest
from pathlib import Path

from subactor_search.indexer import index_fleet
from subactor_search.query import compile_query, match_expression, fold
from subactor_search.search import ask


class SearchImprovementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.db = Path(self.temp.name) / "private" / "index.sqlite"

        # Create sample repo 1: desktop control
        repo1 = self.root / "autogrammar" / "gillm"
        repo1.mkdir(parents=True)
        (repo1 / "README.md").write_text("# Gillm\n\nPC Desktop GUI control and key injection with xdotool and wtype.\n")
        (repo1 / "pyproject.toml").write_text('[project]\nname="gillm"\nversion="0.1.0"\n')

        # Create sample repo 2: terminal session monitoring
        repo2 = self.root / "semcod" / "termbot"
        repo2.mkdir(parents=True)
        (repo2 / "README.md").write_text("# Termbot\n\nTerminal console session watcher and periodic reply automation.\n")
        (repo2 / "pyproject.toml").write_text('[project]\nname="termbot"\nversion="0.1.0"\n')

        index_fleet(self.db, self.root)

    def test_synonym_expansion_desktop_control(self):
        # Query in Polish with conversational framing and unaccented/inflected forms
        query_text = "znalezienia projektow ktore umieja kontrolowac pulpit"
        res = ask(self.db, query_text)
        self.assertEqual(res["status"], "ok")
        projects = [e["project"] for e in res["evidence"]]
        self.assertIn("autogrammar/gillm", projects)

    def test_stop_words_filtering(self):
        ids = ["autogrammar/gillm", "semcod/termbot"]
        # All conversational filler words should be stripped
        q = compile_query("znalezienia wszystkich projektow ktore umieja kontrolowac w celu wykonania zadania", ids)
        # Only meaningful search terms should remain
        self.assertIn("kontrolowac", q.text)
        self.assertNotIn("wszystkich", q.text)
        self.assertNotIn("umieja", q.text)
        self.assertNotIn("znalezienia", q.text)
        self.assertNotIn("celu", q.text)

    def test_explicit_or_operator(self):
        # Query with explicit OR
        res = ask(self.db, 'text:"wtype OR termbot"')
        self.assertEqual(res["status"], "ok")
        projects = {e["project"] for e in res["evidence"]}
        self.assertIn("autogrammar/gillm", projects)
        self.assertIn("semcod/termbot", projects)

    def test_query_relaxation_multi_term(self):
        # Query with terms across multiple domains: 'desktop console'
        # Neither repo has BOTH words, but relaxed fallback will retrieve both!
        res = ask(self.db, "desktop console")
        self.assertEqual(res["status"], "ok")
        projects = {e["project"] for e in res["evidence"]}
        self.assertIn("autogrammar/gillm", projects)
        self.assertIn("semcod/termbot", projects)

    def test_ask_limit_parameter(self):
        res1 = ask(self.db, "project:*", limit=1)
        self.assertEqual(len(res1["evidence"]), 1)
        self.assertEqual(res1["query"]["limit"], 1)

        with self.assertRaises(ValueError):
            ask(self.db, "project:*", limit=0)

        with self.assertRaises(ValueError):
            ask(self.db, "project:*", limit=999)

    def test_generic_aliases_prevent_repo_hijacking(self):
        ids = ["subactor/shell", "autogrammar/tillm", "semcod/termbot"]
        # Searching for 'shell llm' must NOT hijack query to project:subactor/shell
        q = compile_query("shell llm client drive", ids)
        self.assertEqual(q.project, "*")
        self.assertIn("shell", q.text)

        # Searching for 'terminal reply' must NOT hijack query
        q2 = compile_query("terminal session reply", ids)
        self.assertEqual(q2.project, "*")

    def test_conversational_task_phrase_does_not_force_task_topic(self):
        ids = ["autogrammar/tillm", "semcod/termbot"]
        q = compile_query("znalezienie projektu do wykonania zadania sprawdzania terminali", ids)
        self.assertNotEqual(q.topic, "tasks")
        self.assertNotEqual(q.kind, "task")

        # But explicit task inquiries still resolve to tasks
        q_tasks = compile_query("Jakie aktualne zadania ma semcod/termbot?", ids)
        self.assertEqual(q_tasks.topic, "tasks")
        self.assertEqual(q_tasks.kind, "task")

    def test_intent_vocabulary_capabilities(self):
        from subactor_search.intent_query import concepts
        caps1 = concepts("sterowanie terminali sesji llm codex claude")
        self.assertIn("terminal-control", caps1)

        caps2 = concepts("kontrola pulpitu okna screenshot focus")
        self.assertIn("desktop-gui-control", caps2)

    def test_extract_project_code_intents(self):
        from subactor_search.intent_code import extract_project_code_intents
        from subactor_search.intent_adapters import adapt
        import json

        pkg = self.root / "semcod" / "agentx" / "src" / "agentx"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text('"""AgentX root."""\n')
        (pkg / "driver.py").write_text(
            'def drive_shell_llm_once(prompt: str) -> str:\n'
            '    """Drive a shell LLM client prompt to terminal and return reply."""\n'
            '    return prompt\n'
        )

        schema = extract_project_code_intents(self.root / "semcod" / "agentx")
        self.assertIsNotNone(schema)
        self.assertEqual(schema["system"]["type"], "code2schema")
        self.assertTrue(len(schema["modules"]) >= 1)

        doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "dummy"}
        records, _, _ = adapt(doc)
        self.assertTrue(len(records) >= 1)
        target = records[0]["target"]
        self.assertEqual(target["symbol"], "drive_shell_llm_once")
        self.assertIn("terminal-control", records[0]["capabilities"])

    def test_intent_search_limit_parameter(self):
        import json
        import threading
        import urllib.request
        from io import StringIO
        from contextlib import redirect_stdout
        from subactor_search.intent_index import index_intents
        from subactor_search.intent_search import search_intents
        from subactor_search.__main__ import main, make_server

        repo3 = self.root / "wellmanifest" / "manifest-tools"
        repo3.mkdir(parents=True)
        (repo3 / "README.md").write_text("# Manifest Tools\nTools for manifest operations.\n")
        (repo3 / "dsl-manifest.json").write_text(json.dumps({
            "schema": "wellmanifest.dsl/manifest/v1",
            "id": "manifest-tools",
            "purpose": "Compile natural language into executable DSL processes",
            "domain": "tools",
            "semantics": {"effectModel": "pure"},
        }))
        index_intents(self.db, self.root)

        res_all = search_intents(self.db, "capability:nl-to-dsl")
        self.assertTrue(len(res_all["results"]) >= 1)

        res_limited = search_intents(self.db, "capability:nl-to-dsl", limit=1)
        self.assertEqual(len(res_limited["results"]), 1)
        self.assertEqual(res_limited["query"]["limit"], 1)

        with self.assertRaises(ValueError):
            search_intents(self.db, "capability:nl-to-dsl", limit=0)
        with self.assertRaises(ValueError):
            search_intents(self.db, "capability:nl-to-dsl", limit=51)
        with self.assertRaises(ValueError):
            search_intents(self.db, "capability:nl-to-dsl", limit="invalid")

        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--db", str(self.db), "intent", "capability:nl-to-dsl", "--limit", "1", "--json"]), 0)
        cli_res = json.loads(out.getvalue())
        self.assertEqual(len(cli_res["results"]), 1)

        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/intent?q=capability:nl-to-dsl&limit=1"
            with urllib.request.urlopen(url) as response:
                self.assertEqual(response.status, 200)
                body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(len(body["results"]), 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_extract_code_intents_single_file_and_toon(self):
        import json
        import threading
        import urllib.request
        from io import StringIO
        from contextlib import redirect_stdout
        from subactor_search.intent_code import extract_project_code_intents, format_code_intents_toon
        from subactor_search.intent_adapters import adapt
        from subactor_search.__main__ import main, make_server

        pkg = self.root / "semcod" / "agentx" / "src" / "agentx"
        pkg.mkdir(parents=True, exist_ok=True)
        single_file = pkg / "driver.py"
        single_file.write_text(
            'def drive_shell_llm_once(prompt: str) -> str:\n'
            '    """Drive a shell LLM client prompt to terminal and return reply."""\n'
            '    return prompt\n',
            encoding="utf-8",
        )
        schema = extract_project_code_intents(single_file)
        self.assertIsNotNone(schema)
        self.assertEqual(len(schema["modules"]), 1)

        doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "live"}
        records, _, _ = adapt(doc)
        self.assertTrue(len(records) >= 1)

        result = {
            "schema": "subactor.search/code-intents/v1",
            "path": str(single_file),
            "modules_count": len(schema["modules"]),
            "records_count": len(records),
            "records": records,
        }
        toon_out = format_code_intents_toon(result)
        self.assertIn("# toon: subactor.search/code-intents/v1", toon_out)
        self.assertIn("drive_shell_llm_once", toon_out)
        self.assertIn("terminal-control", toon_out)

        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["extract-intent", str(single_file), "--toon"]), 0)
        self.assertIn("# toon: subactor.search/code-intents/v1", out.getvalue())

        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/intent/extract?path={single_file}&format=toon"
            with urllib.request.urlopen(url) as response:
                self.assertEqual(response.status, 200)
                body = response.read().decode("utf-8")
                self.assertIn("# toon: subactor.search/code-intents/v1", body)
        finally:
            server.shutdown()
            server.server_close()

    def test_code_intent_filtering_and_ast_fallback(self):
        import json
        import threading
        import urllib.request
        from io import StringIO
        from contextlib import redirect_stdout
        from unittest.mock import patch
        from subactor_search.intent_code import (
            extract_project_code_intents,
            filter_code_intents,
            format_code_intents_toon,
            _classify_cqrs_role,
            _detect_side_effects,
            _ast_extract_module,
        )
        from subactor_search.intent_adapters import adapt
        from subactor_search.__main__ import main, make_server

        # 1. Test AST helper unit functions directly
        self.assertEqual(_classify_cqrs_role("get_item", "Returns item", ["fetch"]), "query")
        self.assertEqual(_classify_cqrs_role("is_ready", None, []), "query")
        self.assertEqual(_classify_cqrs_role("save_profile", "Persist changes", ["write"]), "command")
        self.assertEqual(_classify_cqrs_role("delete_record", None, []), "command")
        self.assertEqual(_classify_cqrs_role("run_orchestration", "Coordinate tasks", ["call", "run", "wait"]), "orchestrator")
        self.assertEqual(_classify_cqrs_role("get_and_run", None, ["Popen"]), "orchestrator")
        self.assertEqual(_classify_cqrs_role("misc_action", "returns value", []), "query")
        self.assertEqual(_classify_cqrs_role("custom_func", "no info", ["a", "b", "c", "d", "e"]), "orchestrator")
        self.assertEqual(_classify_cqrs_role("unknown_func", "no hints", []), "unknown")

        self.assertIn("filesystem", _detect_side_effects(["open", "write"]))
        self.assertIn("network", _detect_side_effects(["requests", "http_get"]))
        self.assertIn("system", _detect_side_effects(["subprocess", "Popen"]))
        self.assertIn("database", _detect_side_effects(["execute", "commit"]))

        # 2. Test multi-function file under AST fallback (mock code2schema -> None)
        pkg = self.root / "semcod" / "ast_test" / "src" / "ast_test"
        pkg.mkdir(parents=True, exist_ok=True)
        py_file = pkg / "operations.py"
        py_file.write_text(
            'def get_agent_status(name: str) -> dict:\n'
            '    """Returns agent health status."""\n'
            '    return {"name": name, "ok": True}\n\n'
            'def save_agent_state(name: str, state: dict) -> None:\n'
            '    """Persist and update agent state to storage."""\n'
            '    open("/tmp/state.txt", "w").write(str(state))\n\n'
            'async def run_pipeline_orchestration(plan: dict) -> None:\n'
            '    """Orchestrates pipeline execution across subactors."""\n'
            '    subprocess.call(["echo", "start"])\n',
            encoding="utf-8",
        )

        with patch("subactor_search.intent_code._try_import_code2schema", return_value=None):
            schema = extract_project_code_intents(py_file)
            self.assertIsNotNone(schema)
            self.assertEqual(schema["system"]["type"], "code2schema")
            self.assertEqual(len(schema["modules"]), 1)
            funcs = schema["modules"][0]["functions"]
            self.assertEqual(len(funcs), 3)

            doc = {"path": "code2schema.json", "body": json.dumps(schema), "digest": "live"}
            records, _, _ = adapt(doc)
            self.assertEqual(len(records), 3)

            # Filtering by role
            queries = filter_code_intents(records, role="query")
            self.assertEqual(len(queries), 1)
            self.assertEqual(queries[0]["target"]["symbol"], "get_agent_status")

            commands = filter_code_intents(records, role="command")
            self.assertEqual(len(commands), 1)
            self.assertEqual(commands[0]["target"]["symbol"], "save_agent_state")

            orchestrators = filter_code_intents(records, role="orchestrator")
            self.assertEqual(len(orchestrators), 1)
            self.assertEqual(orchestrators[0]["target"]["symbol"], "run_pipeline_orchestration")

            # Filtering by stage
            exec_stage = filter_code_intents(records, stage="execute")
            self.assertEqual(len(exec_stage), 1)
            self.assertEqual(exec_stage[0]["target"]["symbol"], "save_agent_state")

            # TOON formatting with filters
            filtered_result = {
                "schema": "subactor.search/code-intents/v1",
                "path": str(py_file),
                "role_filter": "query",
                "stage_filter": "extract",
                "modules_count": 1,
                "records_count": len(queries),
                "records": queries,
            }
            toon_text = format_code_intents_toon(filtered_result)
            self.assertIn("role_filter: query", toon_text)
            self.assertIn("stage_filter: extract", toon_text)
            self.assertIn("records_count: 1", toon_text)
            self.assertIn("get_agent_status", toon_text)
            self.assertNotIn("save_agent_state", toon_text)

        # 3. Test non-existent path and empty directory
        self.assertIsNone(extract_project_code_intents(self.root / "does_not_exist_xyz"))
        empty_dir = self.root / "empty_dir_xyz"
        empty_dir.mkdir(exist_ok=True)
        self.assertIsNone(extract_project_code_intents(empty_dir))

        # 4. Test code2schema exception triggers AST fallback
        class FailingC2S:
            def extract_module(self, path):
                raise RuntimeError("code2schema extraction simulated failure")
        with patch("subactor_search.intent_code._try_import_code2schema", return_value=FailingC2S()):
            fallback_schema = extract_project_code_intents(py_file)
            self.assertIsNotNone(fallback_schema)
            self.assertEqual(len(fallback_schema["modules"]), 1)

        # 5. CLI filtering test
        out_cli = StringIO()
        with redirect_stdout(out_cli):
            code = main(["extract-intent", str(py_file), "--role", "command", "--toon"])
            self.assertEqual(code, 0)
        cli_val = out_cli.getvalue()
        self.assertIn("role_filter: command", cli_val)
        self.assertIn("save_agent_state", cli_val)
        self.assertNotIn("get_agent_status", cli_val)

        # 6. HTTP server filtering test
        server = make_server(self.db, port=0)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/intent/extract?path={py_file}&role=query&format=toon"
            with urllib.request.urlopen(url) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read().decode("utf-8")
                self.assertIn("role_filter: query", body)
                self.assertIn("get_agent_status", body)
                self.assertNotIn("save_agent_state", body)
        finally:
            server.shutdown()
            server.server_close()

    def test_autoupdate_lifecycle(self):
        import io
        import json
        import os
        import time
        from pathlib import Path
        from unittest.mock import patch, MagicMock
        from subactor_search.autoupdate import (
            _is_newer,
            _get_cache_dir,
            _spawn_detached_check,
            check_for_updates,
        )

        # 1. Test _is_newer version comparison
        self.assertTrue(_is_newer("1.0.0", "0.9.0"))
        self.assertFalse(_is_newer("0.9.0", "1.0.0"))
        self.assertFalse(_is_newer("1.0.0", "1.0.0"))
        self.assertTrue(_is_newer("0.2.1", "0.2.0"))

        # Test fallback parser when packaging fails
        with patch.dict("sys.modules", {"packaging": None, "packaging.version": None}):
            self.assertTrue(_is_newer("2.1.0", "2.0.5"))
            self.assertFalse(_is_newer("2.0.0", "2.1.0"))

        # 2. Test _get_cache_dir
        temp_path = Path(self.temp.name)
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(temp_path / "custom_cache")}):
            cache_dir = _get_cache_dir("test_pkg")
            self.assertTrue(cache_dir.is_dir())
            self.assertEqual(cache_dir.parent.name, "custom_cache")

        # 3. Test _spawn_detached_check
        with patch("subprocess.Popen") as mock_popen:
            _spawn_detached_check("test_pkg", "1.0.0", temp_path / "cache.json")
            self.assertTrue(mock_popen.called)
            call_kwargs = mock_popen.call_args[1]
            self.assertTrue(call_kwargs.get("start_new_session"))

        # Exception resilience in _spawn_detached_check
        with patch("subprocess.Popen", side_effect=OSError("spawn failed")):
            # Must not raise
            _spawn_detached_check("test_pkg", "1.0.0", temp_path / "cache.json")

        # 4. Test check_for_updates suppression in CI
        with patch.dict(os.environ, {"CI": "1"}), patch("importlib.metadata.version") as mock_ver:
            check_for_updates("test_pkg")
            self.assertFalse(mock_ver.called)

        with patch.dict(os.environ, {"NO_AUTOUPDATE": "1"}, clear=False), patch("importlib.metadata.version") as mock_ver:
            check_for_updates("test_pkg")
            self.assertFalse(mock_ver.called)

        # Missing package metadata handled cleanly
        with patch.dict(os.environ, {"CI": "", "NO_AUTOUPDATE": ""}, clear=False):
            with patch("importlib.metadata.version", side_effect=Exception("PackageNotFoundError")):
                check_for_updates("nonexistent_pkg_xyz")

        # Notice output on stderr when cached version is newer
        test_cache_dir = temp_path / "test_notice_cache" / "sample_tool"
        test_cache_dir.mkdir(parents=True)
        cache_file = test_cache_dir / "update_check.json"
        cache_file.write_text(json.dumps({
            "last_check": time.time(),
            "current_version": "1.0.0",
            "latest_version": "1.1.0",
        }), encoding="utf-8")

        stderr_buf = io.StringIO()
        with patch.dict(os.environ, {"CI": "", "NO_AUTOUPDATE": "", "XDG_CACHE_HOME": str(temp_path / "test_notice_cache")}):
            with patch("importlib.metadata.version", return_value="1.0.0"):
                with patch("sys.stderr", stderr_buf):
                    check_for_updates("sample_tool", ttl_seconds=86400)
        notice = stderr_buf.getvalue()
        self.assertIn("sample_tool", notice)
        self.assertIn("1.0.0 → 1.1.0", notice)

    def test_http_server_error_boundaries(self):
        import json
        import threading
        import urllib.request
        import urllib.error
        from subactor_search.__main__ import make_server

        server = make_server(self.db, port=0)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        try:
            # 1. 404 Not Found on unknown GET route
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/unknown_route_xyz")
            self.assertEqual(ctx.exception.code, 404)

            # 2. 400 Bad Request on missing parameters in /intent/extract
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/intent/extract")
            self.assertEqual(ctx.exception.code, 400)

            # 3. 400 Bad Request on non-existent path in /intent/extract
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/intent/extract?path=/path/does/not/exist/xyz")
            self.assertEqual(ctx.exception.code, 400)

            # 4. 400 Bad Request on missing input/output in /pipeline/validate
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/pipeline/validate")
            self.assertEqual(ctx.exception.code, 400)

            # 5. 400 Bad Request on missing input/output in /pipeline/simulate
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/pipeline/simulate")
            self.assertEqual(ctx.exception.code, 400)

            # 6. 400 Bad Request on missing input/output in /pipeline/diagnose
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/pipeline/diagnose")
            self.assertEqual(ctx.exception.code, 400)

            # 7. 400 Bad Request on missing input/output in /toolchain
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/toolchain")
            self.assertEqual(ctx.exception.code, 400)

            # 8. POST /pipeline/validate with valid JSON plan
            req_valid = urllib.request.Request(
                f"{base_url}/pipeline/validate",
                data=b'{"steps": []}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_valid) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertIn("valid", body)

            # 9. POST /pipeline/simulate with valid JSON plan
            req_sim = urllib.request.Request(
                f"{base_url}/pipeline/simulate",
                data=b'{"steps": []}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_sim) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertIn("success", body)

            # 10. POST to unknown endpoint -> 404
            req_404 = urllib.request.Request(
                f"{base_url}/other_endpoint",
                data=b'{}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_404)
            self.assertEqual(ctx.exception.code, 404)

        finally:
            server.shutdown()
            server.server_close()


