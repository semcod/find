"""code2llm.projection/v1 canary: bounded reuse of analyzer projections.

The projections.json artifact (code2llm -f projections) is a versioned
symbol catalog. The adapter must surface symbol provenance without ever
importing analyzer internals, keep record bounds, and flag truncated
catalogs instead of silently indexing a stale subset.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from subactor_search.indexer import acquire
from subactor_search.intent_adapters import VERSION as ADAPTER_VERSION, adapt
from subactor_search.intent_index import index_intents
from subactor_search.intent_search import search_intents
from subactor_search.storage import connect


def projection_document(records, *, truncated=False, version="0.5.183"):
    return {
        "schema": "code2llm.projection/v1",
        "producer": {"tool": "code2llm", "version": version},
        "project": {"path": "sample", "analysis_mode": "standard"},
        "stats": {"files": 2, "lines": 40, "symbols": len(records), "truncated": truncated},
        "records": records,
        "digest": "sha256:" + "0" * 64,
    }


def symbol_record(kind, name, file, line):
    return {"kind": kind, "symbol": name, "file": file, "line": line,
            "digest": "sha256:" + "1" * 64}


class ProjectionAdapterTests(unittest.TestCase):
    def doc(self, document):
        body = json.dumps(document)
        return {"path": "projections.json", "body": body,
                "digest": hashlib.sha256(body.encode()).hexdigest(), "kind": "analysis"}

    def test_records_carry_symbol_provenance_and_analyzer_basis(self):
        document = projection_document([
            symbol_record("function", "mod.Engine.run", "pkg/engine.py", 40),
            symbol_record("class", "mod.Engine", "pkg/engine.py", 12),
        ])
        records, quality, gaps = adapt(self.doc(document))
        self.assertEqual(gaps, [])
        self.assertEqual(len(records), 2)
        first = records[0]
        self.assertEqual(first["source_schema"], "code2llm.projection/v1")
        self.assertEqual(first["basis"], "analyzer_report")
        self.assertEqual(first["stage"], "extract")
        self.assertEqual(first["target"]["symbol"], "mod.Engine.run")
        self.assertEqual(first["target"]["reported_file"], "pkg/engine.py")
        self.assertEqual(first["target"]["reported_line"], 40)
        self.assertFalse(first["target"]["source_verified"])
        self.assertIn("code2llm.function", first["capabilities"])
        self.assertEqual(first["evidence"]["path"], "projections.json")
        self.assertEqual(first["evidence"]["sha256"],
                         self.doc(document)["digest"])

    def test_invalid_records_are_gaps_not_guesses(self):
        document = projection_document([{"kind": "function"}])
        records, _, gaps = adapt(self.doc(document))
        self.assertEqual(records, [])
        self.assertEqual(gaps, ["projections.json:invalid_projection_record"])

    def test_truncated_and_oversized_catalogs_flag_record_limit(self):
        truncated = projection_document(
            [symbol_record("function", "a", "a.py", 1)], truncated=True)
        _, _, gaps = adapt(self.doc(truncated))
        self.assertIn("projections.json:record_limit", gaps)

        oversized = projection_document(
            [symbol_record("function", f"f{i}", "a.py", i) for i in range(600)])
        records, _, gaps = adapt(self.doc(oversized))
        self.assertEqual(len(records), 512)
        self.assertIn("projections.json:record_limit", gaps)

    def test_unrelated_json_is_ignored(self):
        body = {"schema": "something.else/v1"}
        records, _, gaps = adapt(self.doc(body))
        self.assertEqual((records, gaps), ([], []))


class ProjectionIndexingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.repo = self.root / "owner" / "sample"
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / "intent.sqlite"

    def test_default_report_path_is_indexed_with_version_bound(self):
        document = projection_document([
            symbol_record("function", "mod.Engine.run", "pkg/engine.py", 40),
        ])
        (self.repo / "code2llm_output").mkdir()
        (self.repo / "code2llm_output" / "projections.json").write_text(
            json.dumps(document), encoding="utf-8")
        summary = index_intents(self.db, self.root)
        self.assertEqual(summary["discovered"], 1)
        hits = search_intents(self.db, "capability:code2llm.function")["results"]
        self.assertTrue(hits)
        match = hits[0]["match"]
        self.assertEqual(match["source_schema"], "code2llm.projection/v1")
        self.assertEqual(match["target"]["symbol"], "mod.Engine.run")
        self.assertEqual(
            match["evidence"]["sha256"],
            hashlib.sha256(
                (self.repo / "code2llm_output" / "projections.json").read_bytes()
            ).hexdigest(),
        )
        # The adapter version participates in the reindex fingerprint, so a
        # semantic change (v6 -> v7) rebuilds projections without content drift.
        self.assertTrue(ADAPTER_VERSION.startswith("intent-adapters/v"))


if __name__ == "__main__":
    unittest.main()
