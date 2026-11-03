"""Tests for intent_code AST extraction and adapt_code_intents_to_records."""

from pathlib import Path
import tempfile
import unittest

from subactor_search.intent_code import extract_project_code_intents
from subactor_search.intent_adapters import adapt_code_intents_to_records


class IntentCodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_adapt_code_intents_empty_and_invalid(self):
        self.assertEqual(adapt_code_intents_to_records({}), [])
        self.assertEqual(adapt_code_intents_to_records(None), [])
        self.assertEqual(adapt_code_intents_to_records({"modules": "invalid"}), [])

    def test_extract_and_adapt_from_source(self):
        mod = self.root / "sample_service.py"
        mod.write_text(
            "def fetch_data(key: str):\n"
            "    '''Queries and retrieves cached records.'''\n"
            "    return {'key': key}\n\n"
            "def save_data(key: str, val: dict):\n"
            "    '''Persists and saves records to storage.'''\n"
            "    open('data.txt', 'w').write(str(val))\n\n"
            "def run_pipeline():\n"
            "    '''Coordinates and orchestrates pipeline steps.'''\n"
            "    fetch_data('a')\n"
            "    save_data('a', {})\n"
        )
        schema_ir = extract_project_code_intents(self.root)
        self.assertIsNotNone(schema_ir)
        self.assertIn("modules", schema_ir)

        records = adapt_code_intents_to_records(schema_ir, repo_name="sample-repo")
        self.assertGreaterEqual(len(records), 3)

        rec_names = {r["name"]: r for r in records}
        self.assertIn("fetch_data", rec_names)
        self.assertIn("save_data", rec_names)
        self.assertIn("run_pipeline", rec_names)

        fetch_rec = rec_names["fetch_data"]
        self.assertEqual(fetch_rec["role"], "query")
        self.assertEqual(fetch_rec["stage"], "extract")
        self.assertEqual(fetch_rec["repo"], "sample-repo")

        save_rec = rec_names["save_data"]
        self.assertEqual(save_rec["role"], "command")
        self.assertEqual(save_rec["stage"], "execute")

        pipe_rec = rec_names["run_pipeline"]
        self.assertIn("cqrs.", " ".join(pipe_rec["capabilities"]))
        self.assertEqual(pipe_rec["repo"], "sample-repo")


if __name__ == "__main__":
    unittest.main()
