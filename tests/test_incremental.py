"""Refresh shortcuts must preserve the output of a fresh content scan."""

import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subactor_search import indexer
from subactor_search.search import ask


def stable_rows(path):
    with sqlite3.connect(path) as db:
        return {
            "projects": db.execute(
                "SELECT id,root,path,head,profile,coverage FROM projects ORDER BY id").fetchall(),
            "documents": db.execute(
                "SELECT project,path,kind,digest,start_line,end_line,body FROM documents "
                "ORDER BY project,path,start_line,end_line,body").fetchall(),
        }


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fleet"
        self.repo = self.root / "owner" / "widget"
        self.repo.mkdir(parents=True)
        self.db = Path(self.temp.name) / "index.sqlite"
        self.write("README.md", "# Example\nSearchable alpha content.\n")
        self.write("pyproject.toml", '[project]\nname="example"\ndescription="alpha"\n')
        self.write("code.py", "print('alpha')\n")

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def refresh(self, **kwargs):
        return indexer.index_fleet(self.db, self.root, **kwargs)

    def assert_fresh_parity(self, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            fresh = Path(directory) / "fresh.sqlite"
            indexer.index_fleet(fresh, self.root, **kwargs)
            self.assertEqual(stable_rows(self.db), stable_rows(fresh))
            for query in ["text:alpha", "text:bravo", "topic:stack", "topic:tasks"]:
                def evidence(db):
                    return [{k: v for k, v in row.items() if k != "indexed_at"}
                            for row in ask(db, query)["evidence"]]
                self.assertEqual(evidence(self.db), evidence(fresh))

    def test_unchanged_refresh_skips_projection_and_retains_rows(self):
        self.refresh()
        before = stable_rows(self.db)
        with patch.object(indexer, "redact", side_effect=AssertionError("redundant redaction")), \
                patch.object(indexer, "extract_profile", side_effect=AssertionError("redundant parsing")):
            result = self.refresh()
        self.assertEqual(result["unchanged"], 1)
        self.assertEqual(stable_rows(self.db), before)

    def test_uncommitted_same_size_same_mtime_edit_changes_evidence(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"], check=True)
        self.refresh()
        file = self.repo / "README.md"
        stat = file.stat()
        file.write_text(file.read_text().replace("alpha", "bravo"))
        os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(self.refresh()["indexed"], 1)
        self.assert_fresh_parity()

    def test_languages_beyond_document_budget_invalidate_projection(self):
        self.refresh(max_files=1)
        (self.repo / "code.py").rename(self.repo / "code.rs")
        self.assertEqual(self.refresh(max_files=1)["indexed"], 1)
        with sqlite3.connect(self.db) as db:
            profile = json.loads(db.execute("SELECT profile FROM projects").fetchone()[0])
        self.assertEqual(profile["languages"], ["Rust"])
        self.assert_fresh_parity(max_files=1)

    def test_selection_limits_and_secret_changes_match_fresh_index(self):
        self.refresh()
        self.write("notes.md", "password: " + "example-value\nalpha safe prose\n")
        self.write("large.md", "alpha documentation\n" * 100)
        self.write("project/ticket-001/README.md", "- **Status**: IN_PROGRESS\nalpha task\n")
        for limits in [{}, {"max_files": 1}, {"max_bytes": 1024}, {}]:
            with self.subTest(limits=limits):
                self.refresh(**limits)
                self.assert_fresh_parity(**limits)
        self.assertNotIn("example-value", str(stable_rows(self.db)))
        self.write("notes.md", "password: " + "changed-value\nbravo safe prose\n")
        self.write("project/ticket-001/README.md", "- **Status**: DONE\nalpha task\n")
        (self.repo / "code.py").unlink()
        self.assertEqual(self.refresh()["indexed"], 1)
        self.assert_fresh_parity()

    def test_unreadable_and_symlink_replacements_remove_cached_evidence(self):
        self.refresh()
        file = self.repo / "code.py"
        file.write_bytes(b"\xff\xfe")
        self.assertEqual(self.refresh()["indexed"], 1)
        self.assert_fresh_parity()
        file.write_bytes(b"alpha\x00binary")
        self.assertEqual(self.refresh()["indexed"], 1)
        self.assert_fresh_parity()
        file.unlink()
        file.symlink_to(self.repo / "README.md")
        self.assertEqual(self.refresh()["indexed"], 1)
        self.assert_fresh_parity()

    def test_failed_refresh_clears_error_on_unchanged_recovery(self):
        self.refresh()
        marker = self.repo / ".git"
        marker.write_text("gitdir: missing\n")
        self.assertEqual(len(self.refresh()["failed"]), 1)
        marker.unlink()
        with patch.object(indexer, "redact", side_effect=AssertionError("redundant redaction")):
            self.assertEqual(self.refresh()["unchanged"], 1)
        self.assert_fresh_parity()

    def test_legacy_fingerprint_and_projection_version_force_rebuild(self):
        self.refresh()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE projects SET fingerprint=?", ("legacy-v3-fingerprint",))
        self.assertEqual(self.refresh()["indexed"], 1)
        with patch.object(indexer, "VERSION", indexer.VERSION + "/new-projection"):
            self.assertEqual(self.refresh()["indexed"], 1)
            self.assertEqual(self.refresh()["unchanged"], 1)
        self.assert_fresh_parity()

    def test_same_id_under_another_root_is_rejected_even_with_identical_bytes(self):
        import shutil
        self.refresh()
        other = self.root.parent / "other"
        shutil.copytree(self.root, other)
        with self.assertRaisesRegex(ValueError, "Kolizja"):
            indexer.index_fleet(self.db, other)
