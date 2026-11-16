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
from unittest.mock import patch

from subactor_search.__main__ import benchmark, make_server
from subactor_search.indexer import chunks, index_fleet
from subactor_search.query import compile_query, parse_dsl
from subactor_search.search import ask, clear_project_cache, projects, status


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

    def test_task_topic_respects_explicit_non_task_kind(self):
        self.write("README.md", "# Workflow\nIN_PROGRESS PLAN BLOCKED\n")
        self.write("src/workflow.py", "# IN_PROGRESS PLAN BLOCKED\n")
        self.refresh()
        for kind, path in [("docs", "README.md"), ("code", "src/workflow.py")]:
            with self.subTest(kind=kind):
                result = ask(self.db, f"project:alpha/widget topic:tasks kind:{kind}")
                self.assertEqual([e["path"] for e in result["evidence"]], [path])
                self.assertEqual(result["evidence"][0]["sha256"],
                                 hashlib.sha256((self.repo / path).read_bytes()).hexdigest())
        self.assertEqual(ask(self.db, "project:alpha/widget topic:tasks")["status"], "no_evidence")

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
        self.assertEqual(record["coverage"]["checkout"]["kind"], "primary")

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

    def test_generic_repo_names_do_not_hijack_nl_scope(self):
        ids = ["a/dsl", "b/dsl", "a/projekty", "a/search", "a/python", "a/widget"]
        for text in ["Które projekty obsługują DSL?", "python search", "Jakie projekty mają testy?"]:
            with self.subTest(text=text):
                self.assertEqual(compile_query(text, ids).project, "*")
        self.assertEqual(compile_query("Które projekty obsługują DSL?", ids).text, "obsluguja dsl")
        self.assertEqual(compile_query("Jak uruchomić widget?", ids).project, "a/widget")
        self.assertEqual(compile_query("Jak uruchomić a/dsl?", ids).project, "a/dsl")
        self.assertEqual(compile_query("project:a/search", ids).project, "a/search")

    def test_tiered_ranking_matches_original_global_order(self):
        # Include all authority tiers, nested README, case differences, BM25
        # ties, multiple chunks and an ID which collides under FTS tokenization.
        for path, text in {
            "README.md": "tests dependencies python\n" * 65,
            "pyproject.toml": '[project]\nname="tests"\ndependencies=["python"]\n',
            "docs/README.md": "tests tests dependencies python\n",
            "README.md.extra.md": "tests dependencies python\n",
            "docs/usage.md": "tests dependencies python\n",
            "src/tests.py": "# tests dependencies python\n",
        }.items():
            self.write(path, text)
        for name in ["widget-copy", "widget_copy"]:
            repo = self.root / "alpha" / name
            repo.mkdir()
            (repo / "Readme.md").write_text("tests dependencies python\n")
        self.refresh()
        from subactor_search.query import match_expression
        from subactor_search.storage import connect
        for scope in ["*", "alpha/*", "alpha/widget", "alpha/widget-copy"]:
            for topic in ["tests", "dependencies"]:
                for limit in [1, 5, 50]:
                    with self.subTest(scope=scope, topic=topic, limit=limit):
                        query = parse_dsl(f"project:{scope} topic:{topic} limit:{limit}")
                        manifest_rank = 0 if topic == "dependencies" else 2
                        db = connect(self.db)
                        try:
                            original = db.execute(
                                "SELECT d.project,d.path,d.start_line FROM search_fts "
                                "JOIN documents d ON d.id=search_fts.rowid "
                                "WHERE search_fts MATCH ? AND d.project GLOB ? "
                                "ORDER BY CASE WHEN d.path IN ('package.json','pyproject.toml','Cargo.toml','go.mod') "
                                f"THEN {manifest_rank} WHEN lower(d.path)='readme.md' THEN 1 "
                                "WHEN d.kind='docs' THEN 3 ELSE 4 END,bm25(search_fts,1,2,2),"
                                "d.project,d.path,d.start_line LIMIT ?",
                                [match_expression(query), scope, limit]).fetchall()
                        finally:
                            db.close()
                        result = ask(self.db, query.dsl())
                        self.assertEqual([(e["project"], e["path"], e["line_start"])
                                          for e in result["evidence"]], [tuple(r) for r in original])

    def test_ranking_and_excerpts_share_snapshot_during_refresh(self):
        from subactor_search.storage import connect
        old_digest = hashlib.sha256((self.repo / "README.md").read_bytes()).hexdigest()
        refreshed = []

        def traced_connect(path):
            db = connect(path)

            def trace(sql):
                if "snippet(search_fts" in sql and not refreshed:
                    refreshed.append(True)
                    self.write("README.md", "# Updated\nA replacement installation guide.\n")
                    self.refresh()

            db.set_trace_callback(trace)
            return db

        with patch("subactor_search.search.connect", traced_connect):
            result = ask(self.db, "project:alpha/widget topic:install")
        self.assertTrue(refreshed)
        self.assertEqual(result["evidence"][0]["sha256"], old_digest)
        self.assertIn("pip install widget", result["evidence"][0]["excerpt"])
        self.assertNotEqual(ask(self.db, "project:alpha/widget topic:install")["evidence"][0]["sha256"], old_digest)

    def test_broad_scopes_preserve_global_scores_and_citations(self):
        from subactor_search.query import match_expression
        from subactor_search.storage import connect

        # Cross both the tiny-scope boundary and the former 128-project bound.
        # Hyphen/underscore names collide in FTS but remain distinct SQL IDs.
        names = [f"widget-{i:03d}" for i in range(129)] + ["widget_000"]
        for i, name in enumerate(names):
            repo = self.root / "scope" / name
            repo.mkdir(parents=True)
            sources = {
                "README.md": "tests dependencies python IN_PROGRESS\n" * (1 + i % 3),
                "pyproject.toml": '[project]\nname="tests"\ndependencies=["python"]\n',
                "docs/README.md": "tests dependencies python IN_PROGRESS\n",
                "src/check.rs" if i < 128 else "src/check.py": "# tests dependencies python IN_PROGRESS\n",
                f"project/ticket-{i + 1:03d}/README.md": "- **Status**: IN_PROGRESS\nTask tests\n",
            }
            for path, body in sources.items():
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body)
        self.refresh()
        cases = [
            "org:scope topic:tests", "org:scope topic:dependencies",
            "org:scope text:tests", "org:scope topic:tasks",
            "org:scope topic:tasks kind:code", "org:scope topic:tests kind:docs",
            "org:scope lang:Rust topic:tests", "org:scope lang:Python text:tests",
            "project:scope/widget-* topic:tests",
            "project:scope/widget-00[0-3] topic:tests",
            "project:scope/widget-00[0-4] topic:tests",
            "project:scope/widget-00[0-4] topic:dependencies",
            "project:scope/widget-000 topic:tests", "project:scope/widget_000 topic:tests",
            "project:scope/* org:alpha topic:tests", "org:missing topic:tests",
            "org:scope lang:Java topic:tests", "org:scope text:absentmarker",
        ]
        for case in cases:
            for limit in [1, 8, 50]:
                with self.subTest(case=case, limit=limit):
                    query = parse_dsl(f"{case} limit:{limit}")
                    predicates = ["d.project GLOB ?", "d.project GLOB ?"]
                    params = [match_expression(query), query.project, query.org + "/*"]
                    if query.kind:
                        predicates.append("d.kind=?")
                        params.append(query.kind)
                    if query.lang:
                        predicates.append("EXISTS(SELECT 1 FROM json_each(p.profile,'$.languages') "
                                          "WHERE lower(value)=lower(?))")
                        params.append(query.lang)
                    authority = ""
                    if query.topic == "tasks":
                        authority = "CAST(substr(d.path,16) AS INTEGER) DESC,d.start_line,"
                    elif query.topic:
                        rank = 0 if query.topic == "dependencies" else 2
                        authority = ("CASE WHEN d.path IN ('package.json','pyproject.toml','Cargo.toml','go.mod') "
                                     f"THEN {rank} WHEN lower(d.path)='readme.md' THEN 1 "
                                     "WHEN d.kind='docs' THEN 3 ELSE 4 END,")
                    # Independent, simple global ranking without project-token
                    # prefilters or tiered candidate queries serves as the oracle.
                    db = connect(self.db)
                    try:
                        expected = db.execute(
                            "SELECT d.project,d.path,d.start_line,d.end_line,d.digest,"
                            "snippet(search_fts,0,'','',' … ',48) FROM search_fts "
                            "JOIN documents d ON d.id=search_fts.rowid JOIN projects p ON p.id=d.project "
                            "WHERE search_fts MATCH ? AND " + " AND ".join(predicates) +
                            " ORDER BY " + authority + "bm25(search_fts,1,2,2),"
                            "d.project,d.path,d.start_line LIMIT ?", params + [limit]).fetchall()
                    finally:
                        db.close()
                    actual = ask(self.db, query.dsl())
                    self.assertEqual(
                        [(e["project"], e["path"], e["line_start"], e["line_end"],
                          e["sha256"], e["excerpt"]) for e in actual["evidence"]],
                        [tuple(row) for row in expected])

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
                     fixture_value]:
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

    def test_git_repository_names_are_not_content_exclusions(self):
        for name in ["logs", "worktrees", "vendor", ".github"]:
            repo = self.root / "alpha" / name
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / "README.md").write_text("RESERVED_NAME_PROJECT\n")
            (repo / "logs").mkdir()
            (repo / "logs/private.md").write_text("GENERATED_LOG_MARKER\n")
        for name in ["logs", "worktrees", ".github", ".cache"]:
            repo = self.root / "beta" / name
            repo.mkdir()
            (repo / "README.md").write_text("NON_PROJECT_MARKER\n")
        (self.root / "alpha" / "linked-logs").symlink_to(
            self.root / "alpha" / "logs", target_is_directory=True)
        result = self.refresh()
        self.assertFalse(result["failed"])
        ids = {p["id"] for p in projects(self.db)}
        self.assertEqual(ids, {"alpha/widget", "beta/other", "alpha/logs",
                               "alpha/worktrees", "alpha/vendor", "alpha/.github"})
        self.assertEqual(len(ask(self.db, "text:RESERVED_NAME_PROJECT")["evidence"]), 4)
        self.assertEqual(ask(self.db, "text:GENERATED_LOG_MARKER")["status"], "no_evidence")
        self.assertEqual(ask(self.db, "text:NON_PROJECT_MARKER")["status"], "no_evidence")

    def test_non_git_artifacts_and_scratch_dirs_are_skipped_without_blocking_git_repos(self):
        git_artifacts = self.root / "alpha" / "artifacts"
        git_artifacts.mkdir()
        subprocess.run(["git", "init", "-q", str(git_artifacts)], check=True)
        (git_artifacts / "README.md").write_text("GIT_ARTIFACTS_REPO_MARKER\n")
        (git_artifacts / "artifacts").mkdir()
        (git_artifacts / "artifacts/report.md").write_text("TRACKED_ARTIFACTS_DOC_MARKER\n")
        subprocess.run(["git", "-C", str(git_artifacts), "add", "."], check=True)

        for name in ["artifacts", "scratch"]:
            scratch_dir = self.root / "beta" / name
            scratch_dir.mkdir()
            (scratch_dir / "README.md").write_text("NON_GIT_SCRATCH_MARKER\n")

        nested_artifacts = self.root / "beta" / "other" / "artifacts"
        nested_artifacts.mkdir()
        (nested_artifacts / "dump.txt").write_text("NESTED_NON_GIT_ARTIFACTS_MARKER\n")

        result = self.refresh()
        self.assertFalse(result["failed"])
        ids = {p["id"] for p in projects(self.db)}
        self.assertEqual(ids, {"alpha/widget", "beta/other", "alpha/artifacts"})
        self.assertEqual(ask(self.db, "text:GIT_ARTIFACTS_REPO_MARKER")["status"], "ok")
        self.assertEqual(ask(self.db, "text:TRACKED_ARTIFACTS_DOC_MARKER")["status"], "ok")
        self.assertEqual(ask(self.db, "text:NON_GIT_SCRATCH_MARKER")["status"], "no_evidence")
        self.assertEqual(ask(self.db, "text:NESTED_NON_GIT_ARTIFACTS_MARKER")["status"], "no_evidence")

    def test_checkout_provenance_distinguishes_real_linked_worktree(self):
        self.write("project/ticket-001/README.md", "- **Status**: IN_PROGRESS\nCHECKOUT_TASK\n")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
        linked = self.root / "beta" / "widget-copy"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "--detach",
                        str(linked), "HEAD"], check=True, capture_output=True)
        self.refresh()
        records = {p["id"]: p for p in projects(self.db)}
        primary = records["alpha/widget"]["coverage"]
        copy = records["beta/widget-copy"]["coverage"]
        self.assertEqual(primary["checkout"]["kind"], "primary")
        self.assertEqual(copy["checkout"]["kind"], "linked-worktree")
        self.assertEqual(primary["checkout"]["git_common_dir"], copy["checkout"]["git_common_dir"])
        self.assertEqual(copy["tasks"]["source"], "linked-worktree")
        self.assertEqual(records["beta/other"]["coverage"]["checkout"]["kind"], "filesystem")
        self.assertEqual(records["beta/other"]["coverage"]["tasks"]["source"], "filesystem")
        self.assertEqual(ask(self.db, "project:beta/widget-copy topic:tasks")["status"], "ok")
        self.assertEqual(status(self.db)["coverage"]["checkout_kinds"],
                         {"primary": 1, "linked-worktree": 1, "filesystem": 1, "unknown": 0})

    def test_scope_refresh_does_not_claim_whole_index_is_fresh(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE projects SET indexed_at='2000-01-01T00:00:00+00:00' "
                       "WHERE id='beta/other'")
        self.refresh(organizations=["alpha"], max_files=1)
        result = status(self.db)
        self.assertEqual(result["last_scan"]["organizations"], ["alpha"])
        self.assertEqual(result["last_scan_root"], str(self.root))
        self.assertEqual(result["coverage"]["scope"], "all_indexed_projects")
        self.assertEqual(result["coverage"]["fresh"], 1)
        self.assertEqual(result["coverage"]["stale"], 1)
        self.assertEqual(result["coverage"]["with_skipped_files"], 1)
        self.assertEqual(result["coverage"]["with_gaps"], 2)
        self.assertEqual(result["coverage"]["currency"], "indexed_snapshot_not_live_readback")

    def test_failed_refresh_preserves_evidence_and_counts_stale_until_recovery(self):
        marker = self.repo / ".git"
        marker.write_text("gitdir: missing-git-directory\n")
        result = self.refresh(organizations=["alpha"])
        self.assertEqual(len(result["failed"]), 1)
        self.assertEqual(result["failed"][0]["error"], "ValueError: git_metadata_unavailable")
        record = projects(self.db, "alpha/widget")[0]
        self.assertTrue(record["stale"])
        self.assertEqual(ask(self.db, "project:alpha/widget text:render_markdown")["status"], "ok")
        self.assertEqual(status(self.db)["coverage"]["refresh_errors"], 1)
        self.assertEqual(status(self.db)["coverage"]["stale"], 1)
        marker.unlink()
        self.refresh(organizations=["alpha"])
        self.assertEqual(status(self.db)["coverage"]["refresh_errors"], 0)
        self.assertFalse(projects(self.db, "alpha/widget")[0]["stale"])

    def test_legacy_index_metadata_is_reported_as_unknown_checkout(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE projects SET coverage='{}' WHERE id='alpha/widget'")
        before = self.db.read_bytes()
        result = status(self.db)
        self.assertEqual(result["coverage"]["checkout_kinds"]["unknown"], 1)
        self.assertEqual(result["coverage"]["fresh"] + result["coverage"]["stale"], 2)
        self.assertEqual(self.db.read_bytes(), before)

    def test_unavailable_checkout_metadata_does_not_discard_source_evidence(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        with patch("subactor_search.indexer.checkout_provenance", side_effect=ValueError):
            self.assertFalse(self.refresh()["failed"])
        record = projects(self.db, "alpha/widget")[0]
        self.assertEqual(record["coverage"]["checkout"]["kind"], "unknown")
        self.assertIn("checkout_provenance_unavailable", record["coverage"]["gaps"])
        self.assertEqual(ask(self.db, "project:alpha/widget text:render_markdown")["status"], "ok")

    def test_empty_index_has_zero_coverage(self):
        empty = Path(self.temp.name) / "empty-fleet"
        empty.mkdir()
        target = Path(self.temp.name) / "empty.sqlite"
        index_fleet(target, empty)
        result = status(target)
        self.assertEqual(result["projects"], 0)
        self.assertEqual(result["coverage"]["fresh"], 0)
        self.assertEqual(result["coverage"]["stale"], 0)
        self.assertFalse(any(result["coverage"]["checkout_kinds"].values()))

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

    def test_project_ids_caching_and_invalidation(self):
        clear_project_cache()
        res1 = ask(self.db, "Jak uruchomić alpha/widget?")
        self.assertEqual(res1["status"], "ok")
        res2 = ask(self.db, "Jak uruchomić alpha/widget?")
        self.assertEqual(res2["status"], "ok")
        self.assertEqual(res1["query"]["project"], res2["query"]["project"])
        clear_project_cache(self.db)
        res3 = ask(self.db, "Jak uruchomić alpha/widget?")
        self.assertEqual(res3["status"], "ok")

    def test_search_toon_serialization_and_interfaces(self):
        from io import StringIO
        from contextlib import redirect_stdout
        from subactor_search.__main__ import main, make_server
        from subactor_search.mcp_server import handle_message
        from subactor_search.search import format_toon

        res = ask(self.db, "project:alpha/widget text:render_markdown")
        toon = format_toon(res)
        self.assertTrue(toon.startswith("# toon: subactor.search/answer/v1"))
        self.assertIn("status: ok", toon)
        self.assertIn("E[", toon)
        self.assertIn("P: alpha/widget", toon)

        # CLI ask --toon
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--db", str(self.db), "ask", "project:alpha/widget text:render_markdown", "--toon"]), 0)
        self.assertIn("# toon: subactor.search/answer/v1", output.getvalue())

        # HTTP format=toon
        server = make_server(self.db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/search?q=project:alpha/widget&format=toon"
            with urllib.request.urlopen(url) as response:
                self.assertEqual(response.status, 200)
                self.assertIn("text/plain", response.headers.get("Content-Type"))
                body = response.read().decode("utf-8")
                self.assertIn("# toon: subactor.search/answer/v1", body)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # MCP search_projects format="toon"
        mcp_res = handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search_projects", "arguments": {"query": "project:alpha/widget", "format": "toon"}}
        }, self.db)
        self.assertIn("# toon: subactor.search/answer/v1", mcp_res["result"]["content"][0]["text"])
        self.assertEqual(mcp_res["result"]["structuredContent"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()

