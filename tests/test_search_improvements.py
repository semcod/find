import tempfile
import unittest
from pathlib import Path

from subactor_search.indexer import index_fleet
from subactor_search.query import compile_query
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
        from unittest.mock import patch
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

    def test_cli_commands_and_error_handling(self):
        import io
        import json
        from unittest.mock import patch
        from contextlib import redirect_stdout, redirect_stderr
        from subactor_search.__main__ import main

        # 1. extract-intent console human-readable output formatting
        pkg = self.root / "semcod" / "sample_cli_intent" / "src" / "sample_pkg"
        pkg.mkdir(parents=True, exist_ok=True)
        py_file = pkg / "tools.py"
        py_file.write_text(
            'def inspect_system_logs() -> str:\n'
            '    """Inspect and extract system log entries for diagnostics."""\n'
            '    return "logs"\n',
            encoding="utf-8",
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["extract-intent", str(py_file)])
        self.assertEqual(code, 0)
        self.assertIn("Wyodrębniono", out.getvalue())
        self.assertIn("inspect_system_logs", out.getvalue())

        # 2. extract-intent --json
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["extract-intent", str(py_file), "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["schema"], "subactor.search/code-intents/v1")
        self.assertTrue(len(parsed["records"]) >= 1)

        # 3. extract-intent on empty folder (no python modules) -> exit 1
        empty_dir = self.root / "empty_dir"
        empty_dir.mkdir(parents=True, exist_ok=True)
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["extract-intent", str(empty_dir)])
        self.assertEqual(code, 1)
        self.assertIn("Nie znaleziono modułów Pythona", err.getvalue())

        # 4. outdated CLI options: --summary, --toon, --json, default
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["outdated", "--root", str(self.root), "--offline", "--summary"])
        self.assertEqual(code, 0)
        self.assertIn("Przeskanowano", out.getvalue())

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["outdated", "--root", str(self.root), "--offline", "--toon"])
        self.assertEqual(code, 0)
        self.assertIn("OUTDATED: projects=", out.getvalue())

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["outdated", "--root", str(self.root), "--offline", "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertIn("results", parsed)
        self.assertIn("summary", parsed)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["outdated", "--root", str(self.root), "--offline"])
        self.assertEqual(code, 0)

        # 5. status and benchmark commands
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--db", str(self.db), "status"])
        self.assertEqual(code, 0)
        status_res = json.loads(out.getvalue())
        self.assertIn("projects", status_res)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--db", str(self.db), "benchmark", "--rounds", "1"])
        self.assertEqual(code, 0)
        bench_res = json.loads(out.getvalue())
        self.assertIn("queries", bench_res)

        # 6. Error handling: ValueError/OSError returns 2 with stderr json
        err = io.StringIO()
        with redirect_stderr(err):
            with patch("subactor_search.__main__.status", side_effect=ValueError("Błędna baza")):
                code = main(["--db", str(self.db), "status"])
        self.assertEqual(code, 2)
        self.assertIn("Błędna baza", err.getvalue())

        # 7. KeyboardInterrupt returns 130
        with patch("subactor_search.__main__.status", side_effect=KeyboardInterrupt()):
            code = main(["--db", str(self.db), "status"])
        self.assertEqual(code, 130)

    def test_http_server_extended_endpoints_and_security(self):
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
            # 1. GET /outdated with json and toon
            url_outdated_json = f"{base_url}/outdated?root={self.root}&offline=true"
            with urllib.request.urlopen(url_outdated_json) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertIn("results", body)
                self.assertIn("summary", body)

            url_outdated_toon = f"{base_url}/outdated?root={self.root}&offline=true&format=toon"
            with urllib.request.urlopen(url_outdated_toon) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read().decode("utf-8")
                self.assertIn("OUTDATED: projects=", body)

            # 2. GET /projects with pattern and limit
            url_projects = f"{base_url}/projects?pattern=*&limit=5"
            with urllib.request.urlopen(url_projects) as resp:
                self.assertEqual(resp.status, 200)
                projects = json.loads(resp.read().decode("utf-8"))
                self.assertIsInstance(projects, list)
                self.assertTrue(len(projects) >= 1)

            # 3. POST Host header validation (403 if non-local)
            req_bad_host = urllib.request.Request(
                f"{base_url}/pipeline/validate",
                data=b'{"steps": []}',
                headers={"Host": "evil.attacker.com", "Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_bad_host)
            self.assertEqual(ctx.exception.code, 403)

            # 4. POST Origin header rejection (403 if Origin present)
            req_origin = urllib.request.Request(
                f"{base_url}/pipeline/validate",
                data=b'{"steps": []}',
                headers={"Origin": "https://attacker.site", "Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_origin)
            self.assertEqual(ctx.exception.code, 403)

            # 5. POST request path too long (414 if len(path) > 8192)
            long_path = "/pipeline/validate?" + ("a" * 8200)
            req_long = urllib.request.Request(
                f"{base_url}{long_path}",
                data=b'{"steps": []}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_long)
            self.assertEqual(ctx.exception.code, 414)

        finally:
            server.shutdown()
            server.server_close()

    def test_mcp_server_validations_and_toon_formatting(self):
        from subactor_search.mcp_server import _tool_response, _select_protocol, PROTOCOL_VERSIONS
        from subactor_search.intent_index import index_intents

        index_intents(self.db, self.root)

        # 1. Protocol selection fallback
        self.assertEqual(_select_protocol("unknown-proto-v99"), PROTOCOL_VERSIONS[0])
        self.assertEqual(_select_protocol("2024-11-05"), "2024-11-05")

        # 2. find_toolchain with format="toon"
        resp = _tool_response("find_toolchain", {
            "input": "natural language",
            "output": "terminal action",
            "format": "toon",
        }, self.db)
        self.assertFalse(resp.get("isError", False))
        self.assertIn("# toon:", resp["content"][0]["text"])

        # 3. diagnose_pipeline_gap with format="toon"
        resp = _tool_response("diagnose_pipeline_gap", {
            "input": "nonexistent_input_type_xyz",
            "output": "nonexistent_output_type_abc",
            "format": "toon",
        }, self.db)
        self.assertFalse(resp.get("isError", False))
        self.assertIn("# toon:", resp["content"][0]["text"])

        # 4. search_intents with format="toon"
        resp = _tool_response("search_intents", {
            "query": "desktop control",
            "format": "toon",
        }, self.db)
        self.assertFalse(resp.get("isError", False))
        self.assertIn("# toon:", resp["content"][0]["text"])

        # 5. check_outdated_dependencies with format="toon"
        resp = _tool_response("check_outdated_dependencies", {
            "offline": True,
            "format": "toon",
        }, self.db)
        self.assertFalse(resp.get("isError", False))
        self.assertIn("OUTDATED: projects=", resp["content"][0]["text"])

        # 6. Validation error: unknown arguments
        resp = _tool_response("list_projects", {
            "pattern": "*",
            "unexpected_param": True,
        }, self.db)
        self.assertTrue(resp["isError"])
        self.assertIn("unknown_arguments:unexpected_param", resp["content"][0]["text"])

        # 7. Validation error: find_toolchain invalid inputs
        resp = _tool_response("find_toolchain", {
            "input": "",
            "output": "out",
        }, self.db)
        self.assertTrue(resp["isError"])
        self.assertIn("input_must_be_1_to_100_characters", resp["content"][0]["text"])

        # 8. Validation error: validate_pipeline_plan non-object
        resp = _tool_response("validate_pipeline_plan", {
            "plan": "not-a-dict",
        }, self.db)
        self.assertTrue(resp["isError"])
        self.assertIn("plan_must_be_an_object", resp["content"][0]["text"])

        # 9. Validation error: list_projects invalid limit
        resp = _tool_response("list_projects", {
            "limit": 0,
        }, self.db)
        self.assertTrue(resp["isError"])
        self.assertIn("limit_must_be_1_to_10000", resp["content"][0]["text"])

    def test_outdated_scanner_error_handling(self):
        from unittest.mock import patch
        import tempfile
        from subactor_search.outdated import get_cache_file, VersionCache

        # 1. get_cache_file handles OSError by falling back to tempdir
        with patch("pathlib.Path.mkdir", side_effect=OSError("Permission denied")):
            cache_file = get_cache_file()
            self.assertIn(tempfile.gettempdir(), str(cache_file))

        # 2. VersionCache.save handles write exceptions gracefully
        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "test_cache.json"
            cache = VersionCache(cache_file=cf)
            cache._entries = {"pkg:pypi/requests": {"version": "2.31.0", "cached_at": 1000}}
            cache._dirty = True
            with patch("pathlib.Path.write_text", side_effect=OSError("Disk full")):
                cache.save()

    def test_serve_cli_port_argument(self):
        from unittest.mock import patch, MagicMock
        from subactor_search.__main__ import main

        mock_server = MagicMock()
        mock_server.server_port = 8766

        with patch("subactor_search.__main__.status", return_value={}), \
             patch("subactor_search.__main__.make_server", return_value=mock_server) as mock_make:
            self.assertEqual(main(["--db", str(self.db), "serve"]), 0)
            mock_make.assert_called_once_with(self.db, port=8766)

        mock_server_custom = MagicMock()
        mock_server_custom.server_port = 9988
        with patch("subactor_search.__main__.status", return_value={}), \
             patch("subactor_search.__main__.make_server", return_value=mock_server_custom) as mock_make:
            self.assertEqual(main(["--db", str(self.db), "serve", "--port", "9988"]), 0)
            mock_make.assert_called_once_with(self.db, port=9988)

    def test_format_toon_includes_sha256_hash(self):
        from subactor_search.search import ask, format_toon

        res = ask(self.db, "desktop")
        self.assertEqual(res["status"], "ok")
        toon = format_toon(res)
        self.assertIn("H: ", toon)
        expected_prefix = res["evidence"][0]["sha256"][:16]
        self.assertIn(f"H: {expected_prefix}...", toon)

    def test_parse_nl_no_hijacking_for_quality_gate_or_runtime_error(self):
        from subactor_search.query import parse_nl

        ids = [
            "semcod/quality", "semcod/runtime", "semcod/core", "semcod/backend",
            "alpha/foo", "beta/bar",
        ]
        q_quality = parse_nl("quality gate", ids)
        self.assertEqual(q_quality.project, "*")
        self.assertEqual(q_quality.topic, "")
        self.assertEqual(q_quality.text, "quality gate")

        q_runtime = parse_nl("runtime error", ids)
        self.assertEqual(q_runtime.project, "*")
        self.assertEqual(q_runtime.topic, "")
        self.assertEqual(q_runtime.text, "runtime error")

        q_snake = parse_nl("start_line task_status", ids)
        self.assertEqual(q_snake.topic, "")
        self.assertEqual(q_snake.text, "start_line task_status")

        # Multi-word query with multiple unprefixed non-generic repo aliases does not crash
        q_multi = parse_nl("foo bar integration check", ids)
        self.assertEqual(q_multi.project, "*")
        self.assertIn("foo", q_multi.text)
        self.assertIn("bar", q_multi.text)

    def test_effect_levels_none_and_code2schema_symbol_lexical_search(self):
        from subactor_search.intent_search import EFFECT_LEVELS, search_intents
        from subactor_search.intent_index import index_intents

        self.assertEqual(EFFECT_LEVELS.get("none"), 0)

        repo = self.root / "semcod" / "symsearch"
        pkg = repo / "src" / "symsearch"
        pkg.mkdir(parents=True, exist_ok=True)
        (repo / "README.md").write_text("# Symsearch\n")
        (pkg / "handlers.py").write_text(
            'def alpha_custom_symbol(x: str) -> str:\n'
            '    """First docstring without function name."""\n'
            '    return x\n\n'
            'def beta_custom_symbol(y: str) -> str:\n'
            '    """Second docstring without function name."""\n'
            '    return y\n',
            encoding="utf-8",
        )
        index_intents(self.db, self.root)

        res_alpha = search_intents(self.db, "text:alpha_custom_symbol")
        self.assertEqual(res_alpha["status"], "ok")
        self.assertEqual(len(res_alpha["results"]), 1)
        self.assertEqual(res_alpha["results"][0]["match"]["target"]["symbol"], "alpha_custom_symbol")

        res_both = search_intents(self.db, "text:handlers")
        symbols = {r["match"]["target"]["symbol"] for r in res_both["results"] if r["match"].get("target")}
        self.assertIn("alpha_custom_symbol", symbols)
        self.assertIn("beta_custom_symbol", symbols)

    def test_ticket_orchestration_intent_and_declared_description_priority(self):
        import json
        from subactor_search.intent_index import index_intents
        from subactor_search.intent_search import search_intents
        from subactor_search.intent_query import compile_intent
        from subactor_search.search import ask
        from subactor_search.indexer import index_fleet

        # 1. Verify NL/DSL compilation for ticket-orchestration
        q_pl = compile_intent("analiza i orkiestracja ticketów w backlogu")
        self.assertEqual(q_pl.capabilities, ("ticket-orchestration",))
        q_en = compile_intent("autonomous ticket execution and planfile dag scheduling")
        self.assertEqual(q_en.capabilities, ("ticket-orchestration",))

        # 2. Verify declared README/pyproject descriptions (priority=4) rank ahead of code2schema functions (priority=3)
        repo_decl = self.root / "semcod" / "planfile-orch"
        repo_decl.mkdir(parents=True, exist_ok=True)
        (repo_decl / "README.md").write_text(
            "# Planfile Orchestrator\n\nAutonomous ticket analysis, backlog prioritization and DAG task orchestration.\n",
            encoding="utf-8",
        )
        (repo_decl / "pyproject.toml").write_text(
            '[project]\nname="planfile-orch"\nversion="0.1.0"\ndescription="Strategic ticket management and task queue orchestration"\n',
            encoding="utf-8",
        )

        repo_fn = self.root / "zzz" / "fn-only"
        repo_fn.mkdir(parents=True, exist_ok=True)
        (repo_fn / "project_schema.json").write_text(
            json.dumps({
                "system": {"type": "code2schema"},
                "modules": [{
                    "path": "src/worker.py",
                    "functions": [{
                        "name": "orchestrate_ticket_queue",
                        "role": "orchestrator",
                        "docstring": "Analyze ticket backlog and orchestrate task queue.",
                        "side_effects": [],
                    }],
                }],
            }),
            encoding="utf-8",
        )

        index_intents(self.db, self.root)
        res = search_intents(self.db, "analiza i orkiestracja ticketów")
        self.assertEqual(res["status"], "ok")
        projects = [r["project"] for r in res["results"]]
        self.assertIn("semcod/planfile-orch", projects)
        self.assertIn("zzz/fn-only", projects)
        self.assertLess(projects.index("semcod/planfile-orch"), projects.index("zzz/fn-only"))
        decl_hit = next(r for r in res["results"] if r["project"] == "semcod/planfile-orch")
        self.assertEqual(decl_hit["match"]["priority"], 4)

        # 3. Verify Polish orchestration/backlog synonyms in FTS5 ask()
        index_fleet(self.db, self.root)
        ask_res = ask(self.db, "autonomiczna orkiestracja backlogu")
        self.assertEqual(ask_res["status"], "ok")
        ask_projects = {e["project"] for e in ask_res["evidence"]}
        self.assertIn("semcod/planfile-orch", ask_projects)

    def test_environment_doql_less_excluded_from_report_paths(self):
        repo = self.root / "semcod" / "env-noise"
        (repo / ".nlp2dsl" / "registry").mkdir(parents=True)
        (repo / "README.md").write_text("# Env Noise Test\nPure repository marker.\n", encoding="utf-8")
        (repo / ".nlp2dsl/registry/environment.json").write_text('{"service":"ENV_JSON_KEEP_MARKER"}', encoding="utf-8")
        (repo / ".nlp2dsl/registry/environment.doql.less").write_text(
            "service ifuri-onedev-host DOQL_LESS_POISON_MARKER\n", encoding="utf-8"
        )
        index_fleet(self.db, self.root)
        self.assertEqual(ask(self.db, "text:ENV_JSON_KEEP_MARKER")["status"], "ok")
        self.assertEqual(ask(self.db, "text:DOQL_LESS_POISON_MARKER")["status"], "no_evidence")

    def test_symlink_aliases_and_sanitized_git_remote_origin(self):
        import subprocess
        from subactor_search.search import projects

        canon = self.root / "paxlet-com" / "bridge"
        canon.mkdir(parents=True)
        (canon / "README.md").write_text("# Bridge\nUNIQUE_ALIAS_REMOTE_MARKER\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(canon)], check=True)
        subprocess.run(
            ["git", "-C", str(canon), "remote", "add", "origin", "https://user:secret_tok@github.com/paxlet-com/bridge.git"],
            check=True,
        )

        # Org symlink heyasa -> paxlet-com and repo symlink subactor/term-link -> semcod/termbot
        (self.root / "heyasa").symlink_to(self.root / "paxlet-com", target_is_directory=True)
        (self.root / "subactor").mkdir(exist_ok=True)
        (self.root / "subactor" / "term-link").symlink_to(self.root / "semcod" / "termbot", target_is_directory=True)

        summary = index_fleet(self.db, self.root)
        self.assertFalse(summary["failed"])

        # Canonical projects are NOT duplicated
        all_ids = {p["id"] for p in projects(self.db)}
        self.assertIn("paxlet-com/bridge", all_ids)
        self.assertNotIn("heyasa/bridge", all_ids)
        self.assertNotIn("subactor/term-link", all_ids)

        # Alias and sanitized remote_origin are searchable
        alias_hits = projects(self.db, pattern="heyasa/bridge")
        self.assertEqual([p["id"] for p in alias_hits], ["paxlet-com/bridge"])
        self.assertEqual(alias_hits[0]["profile"]["aliases"], ["heyasa/bridge"])
        self.assertEqual(alias_hits[0]["profile"]["remote_origin"], "github.com/paxlet-com/bridge")
        self.assertNotIn("secret_tok", alias_hits[0]["profile"]["remote_origin"])

        sub_hits = projects(self.db, pattern="subactor/term-link")
        self.assertEqual([p["id"] for p in sub_hits], ["semcod/termbot"])
        self.assertEqual(sub_hits[0]["profile"]["aliases"], ["subactor/term-link"])

        res_alias = ask(self.db, "project:heyasa/bridge text:UNIQUE_ALIAS_REMOTE_MARKER")
        self.assertEqual(res_alias["status"], "ok")
        self.assertEqual(res_alias["evidence"][0]["project"], "paxlet-com/bridge")

    def test_credential_and_secret_code_files_redacted_while_configs_stay_blocked(self):
        repo = self.root / "multigit-com" / "vault-bridge"
        (repo / "src").mkdir(parents=True)
        (repo / "docs").mkdir(parents=True)
        fixture_tok = "ghp_" + "987654321098765432109876"
        (repo / "src" / "credential_vault.py").write_text(
            f'# CREDENTIAL_PY_MARKER\napi_key = "{fixture_tok}"\ndef fetch_forge_token(): pass\n',
            encoding="utf-8",
        )
        (repo / "docs" / "secret_guide.md").write_text(
            "SECRET_MD_MARKER\npassword = inline_pw_value\n",
            encoding="utf-8",
        )
        (repo / "credentials.json").write_text('{"marker":"CRED_JSON_BLOCKED_MARKER"}', encoding="utf-8")
        (repo / "secrets.yaml").write_text("token: SECRET_YAML_BLOCKED_MARKER\n", encoding="utf-8")

        index_fleet(self.db, self.root)
        py_res = ask(self.db, "text:CREDENTIAL_PY_MARKER")
        self.assertEqual(py_res["status"], "ok")
        self.assertNotIn(fixture_tok, py_res["evidence"][0]["excerpt"])
        md_res = ask(self.db, "text:SECRET_MD_MARKER")
        self.assertEqual(md_res["status"], "ok")
        self.assertNotIn("inline_pw_value", md_res["evidence"][0]["excerpt"])
        self.assertEqual(ask(self.db, "text:CRED_JSON_BLOCKED_MARKER")["status"], "no_evidence")
        self.assertEqual(ask(self.db, "text:SECRET_YAML_BLOCKED_MARKER")["status"], "no_evidence")

    def test_git_forge_sync_intent_and_auto_index_with_skip_opt_out(self):
        import json
        from contextlib import redirect_stdout
        from io import StringIO
        from subactor_search.__main__ import main
        from subactor_search.intent_query import compile_intent
        from subactor_search.intent_search import search_intents

        q_pl = compile_intent("synchronizacja repozytoriów git i planfile")
        self.assertEqual(q_pl.capabilities, ("git-forge-sync",))
        q_en = compile_intent("Synchronize GitHub and GitLab repositories with Planfile")
        self.assertEqual(q_en.capabilities, ("git-forge-sync",))

        repo = self.root / "multigit-com" / "sync-engine"
        repo.mkdir(parents=True)
        (repo / "README.md").write_text(
            "# Multigit Sync Engine\n\nSynchronize GitHub, GitLab and Gitea repositories with Planfile.\n",
            encoding="utf-8",
        )
        (repo / "pyproject.toml").write_text(
            '[project]\nname="multigit-sync"\nversion="0.1.0"\n'
            'description="Multi-forge git repository and planfile synchronization"\n',
            encoding="utf-8",
        )

        # --skip-intents skips intent indexing
        db_skip = Path(self.temp.name) / "skip.sqlite"
        out_skip = StringIO()
        with redirect_stdout(out_skip):
            self.assertEqual(main(["--db", str(db_skip), "index", "--root", str(self.root), "--skip-intents"]), 0)
        res_skip = json.loads(out_skip.getvalue())
        self.assertNotIn("intents", res_skip)

        # Default index builds intents automatically
        out_full = StringIO()
        with redirect_stdout(out_full):
            self.assertEqual(main(["--db", str(self.db), "index", "--root", str(self.root)]), 0)
        res_full = json.loads(out_full.getvalue())
        self.assertIn("intents", res_full)
        self.assertGreaterEqual(res_full["intents"]["indexed"], 1)

        hits = search_intents(self.db, "synchronizacja repozytoriów git i planfile")
        self.assertEqual(hits["status"], "ok")
        self.assertIn("multigit-com/sync-engine", [r["project"] for r in hits["results"]])

    def test_multi_text_grouping_and_similar_projects_across_interfaces(self):
        import json
        import threading
        from contextlib import redirect_stdout
        from io import StringIO
        from urllib.parse import urlencode
        from urllib.request import urlopen
        from subactor_search.__main__ import main, make_server
        from subactor_search.mcp_server import handle_message
        from subactor_search.search import similar_projects

        r1 = self.root / "multigit-com" / "alpha-sync"
        r1.mkdir(parents=True)
        (r1 / "README.md").write_text("# Alpha Sync\nSHARED_FORGE_TOKEN planfile github sync.\n", encoding="utf-8")
        (r1 / "a.py").write_text("def a(): return 'SHARED_FORGE_TOKEN github'\n", encoding="utf-8")
        (r1 / "b.py").write_text("def b(): return 'SHARED_FORGE_TOKEN planfile'\n", encoding="utf-8")
        (r1 / "pyproject.toml").write_text(
            '[project]\nname="alpha-sync"\ndependencies=["lockerless>=0.4", "httpx"]\n',
            encoding="utf-8",
        )

        r2 = self.root / "multigit-com" / "beta-sync"
        r2.mkdir(parents=True)
        (r2 / "README.md").write_text("# Beta Sync\nSHARED_FORGE_TOKEN gitlab forge sync.\n", encoding="utf-8")
        (r2 / "pyproject.toml").write_text(
            '[project]\nname="beta-sync"\ndependencies=["lockerless>=0.5", "httpx"]\n',
            encoding="utf-8",
        )

        index_fleet(self.db, self.root)

        # Repeated text: concatenation in DSL
        multi_q = compile_query("text:SHARED_FORGE_TOKEN text:github group:project", ["multigit-com/alpha-sync"])
        self.assertEqual(multi_q.text, "SHARED_FORGE_TOKEN github")
        self.assertEqual(multi_q.group, "project")
        multi_res = ask(self.db, "text:SHARED_FORGE_TOKEN text:github group:project")
        self.assertEqual(multi_res["status"], "ok")
        self.assertEqual([e["project"] for e in multi_res["evidence"]], ["multigit-com/alpha-sync"])

        # Ungrouped returns multiple chunks from alpha-sync; grouped returns 1 per project
        ungrouped = ask(self.db, "text:SHARED_FORGE_TOKEN")
        alpha_chunks = [e for e in ungrouped["evidence"] if e["project"] == "multigit-com/alpha-sync"]
        self.assertGreaterEqual(len(alpha_chunks), 2)

        grouped = ask(self.db, "text:SHARED_FORGE_TOKEN", group_by_project=True)
        proj_ids = [e["project"] for e in grouped["evidence"]]
        self.assertEqual(len(proj_ids), len(set(proj_ids)))
        self.assertEqual(set(proj_ids), {"multigit-com/alpha-sync", "multigit-com/beta-sync"})

        # Similarity search library + CLI + HTTP + MCP
        sim = similar_projects(self.db, "multigit-com/alpha-sync", limit=5)
        self.assertEqual(sim["status"], "ok")
        self.assertEqual(sim["results"][0]["project"], "multigit-com/beta-sync")
        self.assertEqual(sim["results"][0]["shared_dependencies"], ["httpx", "lockerless"])

        out_cli = StringIO()
        with redirect_stdout(out_cli):
            self.assertEqual(main(["--db", str(self.db), "similar", "multigit-com/alpha-sync", "--toon"]), 0)
        self.assertIn("# toon: subactor.search/similar/v1", out_cli.getvalue())
        self.assertIn("multigit-com/beta-sync", out_cli.getvalue())

        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url_grp = f"http://127.0.0.1:{server.server_port}/search?" + urlencode({"q": "text:SHARED_FORGE_TOKEN", "group": "project"})
            with urlopen(url_grp) as resp:
                http_grp = json.load(resp)
            http_pids = [e["project"] for e in http_grp["evidence"]]
            self.assertEqual(len(http_pids), len(set(http_pids)))

            url_sim = f"http://127.0.0.1:{server.server_port}/similar?" + urlencode({"project": "multigit-com/alpha-sync"})
            with urlopen(url_sim) as resp:
                http_sim = json.load(resp)
            self.assertEqual(http_sim["results"][0]["project"], "multigit-com/beta-sync")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        mcp_grp = handle_message(
            {
                "jsonrpc": "2.0", "id": 101, "method": "tools/call",
                "params": {"name": "search_projects", "arguments": {"query": "text:SHARED_FORGE_TOKEN", "group_by_project": True}},
            },
            self.db,
        )
        mcp_pids = [e["project"] for e in mcp_grp["result"]["structuredContent"]["evidence"]]
        self.assertEqual(len(mcp_pids), len(set(mcp_pids)))

        mcp_sim = handle_message(
            {
                "jsonrpc": "2.0", "id": 102, "method": "tools/call",
                "params": {"name": "similar_projects", "arguments": {"project": "multigit-com/alpha-sync", "format": "toon"}},
            },
            self.db,
        )
        self.assertIn("# toon: subactor.search/similar/v1", mcp_sim["result"]["content"][0]["text"])
        self.assertEqual(mcp_sim["result"]["structuredContent"]["results"][0]["project"], "multigit-com/beta-sync")





