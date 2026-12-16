"""Cross-language benchmark discovery must remain evidence-backed and scoped."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from subactor_search.indexer import index_fleet
from subactor_search.search import ask


class BenchmarkSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "projects"
        self.db = Path(temp.name) / "search.sqlite"
        for name, description in {
            "lab/metronome": "Repeatable performance measurements and correctness checks for Orion components",
            "lab/signals": "Addressable benchmark registry and anomaly matcher",
            "lab/chooser": "Benchmark for comparing Atlas models",
            "lab/tasks": "Benchmarks for code generation and refactoring models",
            "misc/unrelated": "Orion Orion Orion Atlas Atlas Atlas registry",
        }.items():
            repo = self.root / name
            repo.mkdir(parents=True)
            (repo / "README.md").write_text(description, encoding="utf-8")
        index_fleet(self.db, self.root)

    def test_polish_measurements_keep_source_and_limit(self):
        for question, wanted in [
            ("Chcę powtarzalnie mierzyć wydajność komponentów Orion", "lab/metronome"),
            ("Szukam rejestru benchmarków z dopasowaniem anomalii", "lab/signals"),
            ("Który projekt porównuje modele Atlas?", "lab/chooser"),
            ("Benchmark modeli do generowania kodu i refaktoryzacji", "lab/tasks"),
        ]:
            with self.subTest(question=question):
                hits = ask(self.db, question, limit=1)["evidence"]
                self.assertEqual([hit["project"] for hit in hits], [wanted])
                source = self.root / wanted / "README.md"
                self.assertEqual(hits[0]["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())

    def test_partial_translation_survives_unknown_term_and_grouping(self):
        result = ask(self.db, "Powtarzalnie mierzyć poprawność dla Xylophon", group_by_project=True)
        self.assertEqual([h["project"] for h in result["evidence"]], ["lab/metronome"])

    def test_dsl_is_literal_and_explicit_repository_stays_scoped(self):
        self.assertFalse(ask(self.db, 'text:"wydajność komponentów"')["evidence"])
        self.assertFalse(ask(self.db, 'text:"Orion zzzz OR Atlas yyyy"')["evidence"])
        scoped = ask(self.db, "W misc/unrelated mierzyć wydajność Orion")
        self.assertEqual([h["project"] for h in scoped["evidence"]], ["misc/unrelated"])

    def test_exact_polish_evidence_precedes_translation(self):
        repo = self.root / "other" / "literal"
        repo.mkdir(parents=True)
        question = "Szukam rejestru benchmarków"
        (repo / "README.md").write_text(question, encoding="utf-8")
        index_fleet(self.db, self.root)
        hits = ask(self.db, question)["evidence"]
        self.assertEqual([h["project"] for h in hits], ["other/literal"])
