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
