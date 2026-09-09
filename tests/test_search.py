import hashlib
import json
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from subactor_search.__main__ import benchmark, make_server
from subactor_search.indexer import chunks, index_fleet
from subactor_search.query import compile_query, parse_dsl
from subactor_search.search import ask, projects, status


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.db = Path(self.temp.name) / "private" / "index.sqlite"
        self.repo = self.root / "alpha" / "widget"
        self.repo.mkdir(parents=True)
        self.write("README.md", "# Widget\n\nA project for documentation generation.\n"
                   "## Installation\npip install widget\n## Tests\npython -m unittest\n")
        self.write("pyproject.toml", '[project]\nname="widget"\nversion="1.2.3"\n'
                   'description="Documentation generator"\ndependencies=["click"]\n')
        self.write("src/main.py", "def render_markdown():\n    return 'sqlite'\n")
        other = self.root / "beta" / "other"
        other.mkdir(parents=True)
        (other / "README.md").write_text("Other project handles payments through zebraqueue.\n")
        (other / "package.json").write_text('{"name":"other","dependencies":{"express":"1"}}')
        self.refresh()

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def refresh(self, **kwargs):
        return index_fleet(self.db, self.root, **kwargs)

    def test_dsl_exact_project_citation_hash_and_lines(self):
        result = ask(self.db, 'project:alpha/widget text:"pip install"')
        self.assertEqual(result["status"], "ok")
        source = result["evidence"][0]
        self.assertEqual(source["project"], "alpha/widget")
        self.assertIn("pip install widget", source["excerpt"])
        self.assertEqual(source["sha256"], hashlib.sha256((self.repo / "README.md").read_bytes()).hexdigest())
        self.assertEqual(source["line_start"], 1)

    def test_nl_polish_install_and_stack(self):
        install = ask(self.db, "Jak uruchomić alpha/widget?")
        self.assertEqual(install["query"]["topic"], "install")
        self.assertIn("pip install widget", install["answer"])
        stack = ask(self.db, "W jakiej technologii napisano alpha/widget?")
        self.assertEqual(stack["query"]["topic"], "stack")
        self.assertEqual(stack["query"]["text"], "")
        self.assertIn("Python", stack["projects"][0]["profile"]["languages"])

    def test_nl_custom_question_retrieves_evidence(self):
        result = ask(self.db, "Gdzie alpha/widget render_markdown?")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["evidence"][0]["path"], "src/main.py")

    def test_current_tasks_are_cited_but_logs_and_closed_tasks_are_excluded(self):
        task = 'project/ticket-001/README.md'
        self.write(task, '# Parallel workers\n\n- **Status**: IN_PROGRESS\n'
                   '- **Workflow state**: EDIT\n\nUse uvicorn workers for planfile.\n')
        self.write('project/ticket-001/ai-codex.md', 'PARTICIPANT_TRANSCRIPT_MARKER')
        self.write('project/ticket-001/intent.json', '{"private":"INTENT_MARKER"}')
        self.write('project/ticket-002/README.md', '# Old task\n- **Status**: DONE\nCLOSED_TASK_MARKER\n')
        self.refresh()
        result = ask(self.db, 'Jakie aktualne zadania ma alpha/widget?')
        self.assertEqual(result['query']['kind'], 'task')
        self.assertEqual(result['evidence'][0]['path'], task)
        self.assertEqual(result['evidence'][0]['sha256'], hashlib.sha256((self.repo/task).read_bytes()).hexdigest())
        specific = ask(self.db, 'project:alpha/widget kind:task text:"uvicorn workers"')
        self.assertEqual(specific['status'], 'ok')
        for marker in ['PARTICIPANT_TRANSCRIPT_MARKER', 'INTENT_MARKER', 'CLOSED_TASK_MARKER']:
            self.assertEqual(ask(self.db, 'text:'+marker)['status'], 'no_evidence')
        self.write(task, '# Parallel workers\n- **Status**: DONE\n')
        self.refresh()
        self.assertEqual(ask(self.db, 'project:alpha/widget topic:tasks')['status'], 'no_evidence')

    def test_task_symlinks_cannot_escape_and_limits_remain_visible(self):
        outside = Path(self.temp.name) / 'private-ticket'
        outside.mkdir()
        (outside/'README.md').write_text('- **Status**: IN_PROGRESS\nTASK_LINK_LEAK\n')
        (self.repo/'project').mkdir()
        (self.repo/'project/ticket-001').symlink_to(outside, target_is_directory=True)
        self.write('project/ticket-002/README.md', '- **Status**: BLOCKED\nTASK_BUDGET_MARKER\n')
        self.refresh(max_files=1)
        record = projects(self.db, 'alpha/widget')[0]
        self.assertEqual(record['coverage']['tasks']['candidate_summaries'], 1)
        self.assertIn('file_limit', record['coverage']['skipped'])
        self.refresh()
        self.assertEqual(ask(self.db, 'text:TASK_LINK_LEAK')['status'], 'no_evidence')
        self.assertEqual(ask(self.db, 'project:alpha/widget topic:tasks')['status'], 'ok')

    def test_latest_task_numbers_survive_file_budget_and_rank_first(self):
        for number in [1, 2, 1000]:
            self.write(f'project/ticket-{number:03d}/README.md',
                       f'# Task {number}\n- **Status**: IN_PROGRESS\nTask marker{number}\n')
        self.refresh(max_files=3)
        result = ask(self.db, 'Jakie aktualne zadania ma alpha/widget?')
        self.assertEqual(result['evidence'][0]['path'], 'project/ticket-1000/README.md')
        self.assertEqual(result['projects'][0]['coverage']['tasks']['candidate_summaries'], 3)
        self.refresh()
        self.assertEqual(ask(self.db, 'project:alpha/widget topic:tasks')['evidence'][0]['path'],
                         'project/ticket-1000/README.md')

    def test_topic_prefers_readme_over_parser_implementation(self):
        self.write("src/install_parser.py", "# installation install installation install\n")
        self.refresh()
        result = ask(self.db, "Jak uruchomić alpha/widget?")
        self.assertEqual(result["evidence"][0]["path"], "README.md")

    def test_unborn_git_repository_is_indexed(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        result = self.refresh()
        self.assertFalse(result["failed"])
        record = projects(self.db, "alpha/widget")[0]
        self.assertIsNone(record["head"])
        self.assertIn("head_unavailable_or_unborn", record["coverage"]["gaps"])

    def test_project_scope_never_falls_back_to_another_repo(self):
        result = ask(self.db, "project:alpha/widget text:zebraqueue")
        self.assertEqual(result["status"], "no_evidence")
        self.assertFalse(result["evidence"])

    def test_unknown_project_remains_empty(self):
        result = ask(self.db, "Jak uruchomić missing/repo?")
        self.assertEqual(result["status"], "no_evidence")
        self.assertFalse(result["projects"])

    def test_ambiguous_short_name_and_negation(self):
        ids = ["a/widget", "b/widget"]
        with self.assertRaisesRegex(ValueError, "Niejednoznaczny"):
            compile_query("Jak uruchomić widget?", ids)
        with self.assertRaisesRegex(ValueError, "negacji"):
            compile_query("Które projekty nie mają testów?", ids)

    def test_dsl_validation_and_round_trip(self):
        for text in ["project:a project:b", "limit:0", "kind:invalid", "limit:100000",
                     "unknown:value", "text:", 'text:"unclosed']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_dsl(text)
        query = parse_dsl('project:alpha/* text:"pip install" limit:3 kind:docs')
        self.assertEqual(parse_dsl(query.dsl()).to_dict(), query.to_dict())

    def test_sql_and_fts_metacharacters_cannot_execute(self):
        result = ask(self.db, """text:"'); DROP TABLE projects; --" """)
        self.assertEqual(result["status"], "no_evidence")
        self.assertEqual(len(projects(self.db)), 2)

    def test_incremental_update_and_delete_remove_old_fts_rows(self):
        self.assertEqual(self.refresh()["unchanged"], 2)
        self.write("src/main.py", "def replacement_unicorn(): pass\n")
        self.refresh()
        self.assertEqual(ask(self.db, "text:render_markdown")["status"], "no_evidence")
        self.assertEqual(ask(self.db, "text:replacement_unicorn")["status"], "ok")
        (self.repo / "src/main.py").unlink()
        self.refresh()
        self.assertEqual(ask(self.db, "text:replacement_unicorn")["status"], "no_evidence")

    def test_scope_pruning_preserves_other_organizations(self):
        moved = self.root.parent / "moved"
        self.repo.rename(moved)
        self.refresh(organizations=["alpha"])
        self.assertEqual([p["id"] for p in projects(self.db)], ["beta/other"])

    def test_secrets_symlinks_and_generated_reports(self):
        self.write(".env", "TOP_SECRET_DONT_INDEX=123")
        self.write("credentials.json", '{"value":"SECRET_FILE_MARKER"}')
        fixture_value = "ghp_" + "123456789012345678901234"
        self.write("notes.md", f"api_key = {fixture_value}\nSafe prose marker.\n")
        outside = Path(self.temp.name) / "outside.md"
        outside.write_text("SYMLINK_LEAK_MARKER")
        (self.repo / "linked.md").symlink_to(outside)
        (self.repo / "linked-dir").symlink_to(outside.parent, target_is_directory=True)
        self.write(".nlp2dsl/registry/environment.json", '{"service":"ENV_REPORT_MARKER"}')
        self.refresh()
        for word in ["TOP_SECRET_DONT_INDEX", "SECRET_FILE_MARKER", "SYMLINK_LEAK_MARKER",
                     "ghp_123456789012345678901234"]:
            self.assertEqual(ask(self.db, "text:" + word)["status"], "no_evidence", word)
        self.assertEqual(ask(self.db, "text:ENV_REPORT_MARKER")["status"], "ok")
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)

    def test_git_ignores_and_worktrees_are_not_projects(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
        self.write(".gitignore", "ignored.md\n")
        self.write("ignored.md", "IGNORED_MARKER")
        self.write(".worktrees/hidden/README.md", "WORKTREE_MARKER")
        self.refresh()
        self.assertEqual(len(projects(self.db)), 2)
        self.assertEqual(ask(self.db, "text:IGNORED_MARKER")["status"], "no_evidence")
        self.assertEqual(ask(self.db, "text:WORKTREE_MARKER")["status"], "no_evidence")

    def test_stale_snapshot_and_limits_are_visible(self):
        self.refresh(max_files=1)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE projects SET indexed_at='2000-01-01T00:00:00+00:00'")
        result = ask(self.db, "project:alpha/widget")
        self.assertTrue(result["projects"][0]["stale"])
        self.assertIn("file_limit", result["projects"][0]["coverage"]["skipped"])

    def test_language_filter_and_fleet_metadata(self):
        result = ask(self.db, "lang:Python text:documentation")
        self.assertTrue(result["evidence"])
        self.assertEqual({e["project"] for e in result["evidence"]}, {"alpha/widget"})
        fleet = ask(self.db, "text:zebraqueue")
        self.assertEqual([p["id"] for p in fleet["projects"]], ["beta/other"])

    def test_long_lines_preserve_line_numbers(self):
        data = list(chunks("abc\n" + "x" * 14000 + "\nend", max_chars=6000))
        self.assertEqual(data[0], (1, 1, "abc"))
        self.assertEqual(data[-1], (3, 3, "end"))
        self.assertTrue(all(row[:2] == (2, 2) for row in data[1:-1]))

    def test_missing_database_is_not_created_by_query(self):
        target = Path(self.temp.name) / "absent.sqlite"
        with self.assertRaises(ValueError):
            ask(target, "text:test")
        self.assertFalse(target.exists())

    def test_http_real_readback_and_invalid_request(self):
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(base + "/search?q=project:alpha/widget") as response:
            result = json.load(response)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        for path in ["/search?q=limit:0", "/projects?limit=-1",
                     "/search?" + "&".join(f"x{i}=1" for i in range(12))]:
            with self.assertRaises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(base + path)
            self.assertEqual(exc.exception.code, 400)
        request = urllib.request.Request(base + "/health", headers={"Origin": "https://example.org"})
        with self.assertRaises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(request)
        self.assertEqual(exc.exception.code, 403)

    def test_benchmark_reports_real_samples(self):
        result = benchmark(self.db, rounds=1)
        self.assertTrue(result["within_budget"])
        self.assertEqual(result["queries"], len(result["samples"]))
        self.assertGreater(result["max_ms"], 0)
        self.assertEqual(status(self.db)["projects"], 2)


if __name__ == "__main__":
    unittest.main()
