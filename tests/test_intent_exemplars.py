"""Tests for calibrated capability exemplar selection and improvement gap policy (#72)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subactor_search.intent_exemplars import (
    POLICY_SCHEMA,
    POLICY_VERSION,
    format_exemplars_toon,
    select_capability_exemplars,
)
from subactor_search.intent_index import index_intents
from subactor_search.intent_search import search_intents


def _fake_git(repo: Path, *_args, **_kwargs) -> bytes:
    return hashlib.sha256(str(repo).encode("utf-8")).hexdigest()[:40].encode("ascii")


class CapabilityExemplarPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.db = Path(self.temp.name) / "intent.sqlite"

    def make_repo(self, project_id: str, files: dict) -> tuple[Path, str]:
        repo = self.root / project_id
        (repo / ".git").mkdir(parents=True, exist_ok=True)
        for rel, content in files.items():
            dest = repo / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            text = content if isinstance(content, str) else json.dumps(content, indent=2)
            dest.write_text(text, encoding="utf-8")
        head = _fake_git(repo).decode("ascii")
        return repo, head

    def index_with_fake_git(self):
        with patch("subactor_search.intent_index.git", side_effect=_fake_git), \
             patch("subactor_search.intent_index._snapshot_core", None):
            return index_intents(self.db, self.root)

    def _seed_pareto_cohort(self) -> tuple[str, str, str]:
        _, head_a = self.make_repo("org/alpha", {
            "dsl-manifest.json": {
                "schema": "wellmanifest.dsl/manifest/v1",
                "id": "alpha-dsl",
                "purpose": "Compile natural language into structured DSL workflows",
                "domain": "workflow",
                "license": "Apache-2.0",
                "platform": "linux",
                "semantics": {"effectModel": "pure"},
                "documentation": {"commands": ["alpha compile"]},
            },
            "intract-scan.json": {
                "schema": "intract.scan/v1",
                "version": "1.0.0",
                "records": [{
                    "file": "src/compiler.py",
                    "line": 10,
                    "scope": "function",
                    "name": "compile_dsl",
                    "symbol_id": "sym-alpha-1",
                    "intent": "nl-to-dsl",
                    "domain": "workflow",
                    "inputs": ["natural-language"],
                    "outputs": ["dsl-manifest"],
                    "effects": ["pure"],
                    "forbidden": ["network"],
                    "validators": ["tests/test_compiler.py::test_compile"],
                    "basis": "declared",
                    "contract_hash": "c" * 64,
                    "source_hash": "a" * 64,
                    "source_binding": {"status": "verified", "verified": True},
                    "license": "Apache-2.0",
                    "platform": "linux",
                }],
            },
        })
        _, head_b = self.make_repo("org/beta", {
            "intract-scan.json": {
                "schema": "intract.scan/v1",
                "version": "1.0.0",
                "records": [{
                    "file": "src/engine.py",
                    "line": 20,
                    "scope": "function",
                    "name": "run_dsl",
                    "symbol_id": "sym-beta-1",
                    "intent": "nl-to-dsl",
                    "domain": "workflow",
                    "inputs": ["natural-language"],
                    "outputs": ["dsl-manifest"],
                    "effects": ["pure"],
                    "basis": "declared",
                    "source_hash": "b" * 64,
                    "source_binding": {"status": "verified", "verified": True},
                    "runtime_verification": "verified",
                    "license": "Apache-2.0",
                    "platform": "linux",
                }],
            },
        })
        _, head_c = self.make_repo("org/gamma", {
            "intract-scan.json": {
                "schema": "intract.scan/v1",
                "version": "1.0.0",
                "records": [{
                    "file": "src/draft.py",
                    "line": 5,
                    "scope": "function",
                    "name": "draft_dsl",
                    "intent": "nl-to-dsl",
                    "domain": "workflow",
                    "inputs": ["natural-language"],
                    "outputs": ["dsl-manifest"],
                    "effects": ["pure"],
                    "basis": "declared",
                    "source_hash": "d" * 64,
                    "source_binding": {"status": "unknown", "verified": False},
                    "license": "Apache-2.0",
                    "platform": "linux",
                }],
            },
        })
        self.index_with_fake_git()
        return head_a, head_b, head_c

    def test_pareto_exemplars_deterministic_ties_and_gap_provenance(self):
        head_a, _, head_c = self._seed_pareto_cohort()
        report = select_capability_exemplars(
            self.db,
            "nl-to-dsl",
            cohort=["org/gamma", "org/beta", "org/alpha"],
            accepted_intent="workflow",
            input_type="natural-language",
            output_type="dsl-manifest",
            io="declared",
            effect="pure",
            platform="linux",
            license_constraint="Apache-2.0",
        )
        self.assertEqual(report["schema"], POLICY_SCHEMA)
        self.assertEqual(report["policy_version"], POLICY_VERSION)
        self.assertEqual(report["status"], "ok")
        self.assertFalse(report["scalar_maturity_score_used"])
        self.assertFalse(report["mutates_source"])
        self.assertEqual([e["project"] for e in report["pareto_exemplars"]], ["org/alpha", "org/beta"])
        self.assertEqual(report["pareto_exemplars"][0]["evidence_vector"], {
            "declaration": "verified",
            "implementation": "verified",
            "behavioral_tests": "verified",
            "runtime_verification": "unknown",
        })
        self.assertEqual(report["pareto_exemplars"][1]["evidence_vector"], {
            "declaration": "verified",
            "implementation": "verified",
            "behavioral_tests": "unknown",
            "runtime_verification": "verified",
        })
        self.assertEqual(len(report["gaps"]), 1)
        gap = report["gaps"][0]
        self.assertEqual(gap["target_repository"], "org/gamma")
        self.assertEqual(gap["source_repository"], "org/alpha")
        self.assertEqual(gap["source_revision"], head_a)
        self.assertEqual(gap["target_revision"], head_c)
        self.assertEqual(gap["source_hash"], "a" * 64)
        self.assertEqual(gap["target_hash"], "d" * 64)
        self.assertEqual(gap["policy_version"], POLICY_VERSION)
        self.assertIn("intract.scan/1.0.0", gap["analyzer_version"])
        self.assertTrue(gap["coverage"]["bounded"])
        self.assertEqual(gap["original_requirement"]["capability"], "nl-to-dsl")
        self.assertIn("implementation: verified -> observed", gap["dimension_deltas"])
        integrated = search_intents(self.db, "capability:nl-to-dsl", cohort=["org/alpha", "org/beta", "org/gamma"])
        self.assertEqual(integrated["exemplar_gap_policy"]["status"], "ok")
        self.assertIn("EXEMPLARS[2]:", format_exemplars_toon(report))

    def test_stale_evidence_rejection_and_intentional_difference_preservation(self):
        self.make_repo("org/current", {
            "intract-scan.json": {
                "schema": "intract.scan/v1",
                "version": "1.0.0",
                "records": [{
                    "file": "src/current.py",
                    "line": 1,
                    "scope": "function",
                    "intent": "dsl-comparison",
                    "inputs": ["dsl-manifest"],
                    "outputs": ["compatibility-report"],
                    "basis": "declared",
                    "source_hash": "1" * 64,
                    "source_binding": {"status": "verified", "verified": True},
                }],
            },
        })
        self.make_repo("org/stale-repo", {
            "intract-scan.json": {
                "schema": "intract.scan/v1",
                "version": "1.0.0",
                "records": [{
                    "file": "src/stale.py",
                    "line": 1,
                    "scope": "function",
                    "intent": "dsl-comparison",
                    "inputs": ["dsl-manifest"],
                    "outputs": ["compatibility-report"],
                    "basis": "declared",
                    "source_hash": "2" * 64,
                    "source_binding": {"status": "stale", "verified": False},
                }],
            },
        })
        self.make_repo("org/divergent", {
            "dsl-manifest.json": {
                "schema": "wellmanifest.dsl/manifest/v1",
                "id": "divergent-dsl",
                "purpose": "Compare DSL manifests and find overlap opportunities",
                "domain": "governance",
                "semantics": {"effectModel": "pure"},
                "documentation": {"commands": ["diverge check"]},
                "mappings": [{
                    "standard": "wellmanifest/dsl",
                    "version": "1.0.0",
                    "relation": "complement",
                    "uri": "https://example.org/dsl",
                }],
            },
            "redup-intent.json": {
                "schema": "redup.intent-duplication/v1",
                "groups": [{
                    "repository": "org/divergent",
                    "capability": "dsl-comparison",
                    "classification": "intentional_divergence",
                    "intentional_divergence": True,
                }],
            },
        })
        self.index_with_fake_git()
        report = select_capability_exemplars(
            self.db,
            "dsl-comparison",
            cohort=["org/current", "org/stale-repo", "org/divergent"],
            io="inferred",
        )
        self.assertEqual([e["project"] for e in report["pareto_exemplars"]], ["org/current"])
        self.assertEqual(len(report["rejected_stale"]), 1)
        self.assertEqual(report["rejected_stale"][0]["project"], "org/stale-repo")
        self.assertEqual(report["rejected_stale"][0]["reason"], "intract_source_binding_stale")
        gaps_by_target = {g["target_repository"]: g for g in report["gaps"]}
        self.assertEqual(gaps_by_target["org/stale-repo"]["status"], "actionable_gap")
        self.assertTrue(gaps_by_target["org/divergent"]["intentional_difference"])
        self.assertEqual(gaps_by_target["org/divergent"]["status"], "intentional_difference_preserved")

    def test_no_capability_match_declared_vs_inferred_and_no_source_writes(self):
        repo_a, _ = self.make_repo("org/readme-only", {
            "README.md": "# Readme Only\n\nGenerate documentation from source code automatically.\n",
        })
        repo_b, _ = self.make_repo("org/sumd-only", {
            "SUMD.md": "# SUMD\n\n- domain: docs\n\nGenerate documentation from source code.\n",
        })
        before_files = {
            p: p.read_bytes()
            for repo in (repo_a, repo_b)
            for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }
        self.index_with_fake_git()
        no_match = select_capability_exemplars(
            self.db,
            "nonexistent-capability",
            cohort=["org/readme-only", "org/sumd-only"],
        )
        self.assertEqual(no_match["status"], "no_capability_match")
        self.assertEqual(no_match["pareto_exemplars"], [])
        decl_mode = select_capability_exemplars(
            self.db,
            "documentation-generation",
            cohort=["org/readme-only", "org/sumd-only"],
            io="declared",
        )
        self.assertEqual(decl_mode["status"], "no_exemplar")
        self.assertEqual(decl_mode["pareto_exemplars"], [])
        for cand in decl_mode["candidates"]:
            self.assertEqual(cand["evidence_vector"]["declaration"], "inferred")
            self.assertEqual(cand["evidence_vector"]["implementation"], "configuration_only")
            self.assertEqual(cand["evidence_vector"]["behavioral_tests"], "unknown")
            self.assertEqual(cand["evidence_vector"]["runtime_verification"], "unknown")
        with self.assertRaises(ValueError):
            select_capability_exemplars(self.db, "documentation-generation", cohort=["org/*"])
        with self.assertRaises(ValueError):
            select_capability_exemplars(self.db, "documentation-generation", cohort=["org/readme-only"])
        after_files = {
            p: p.read_bytes()
            for repo in (repo_a, repo_b)
            for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }
        self.assertEqual(before_files, after_files)


if __name__ == "__main__":
    unittest.main()
