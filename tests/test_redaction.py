"""Parity and adversarial tests for Rust and Python redaction hot path."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from subactor_search import indexer
from subactor_search.indexer import _py_redact, _snapshot_core, redact, redact_batch


class TestRedactionParity(unittest.TestCase):
    """Verify byte-for-byte parity and secret eradication across Python and Rust."""

    def test_extension_loaded(self):
        if _snapshot_core is None:
            self.skipTest("Rust search_snapshot_core extension is not compiled in this environment")
        self.assertIsNotNone(_snapshot_core, "Rust search_snapshot_core extension should be loaded")

    def test_token_redaction_parity(self):
        cases = [
            ("val: " + "ghp_1234567890123456", "val: [REDACTED]"),
            ("val: " + "GHP_1234567890123456", "val: [REDACTED]"),
            ("val: " + "gho_1234567890123456", "val: [REDACTED]"),
            ("val: " + "ghu_1234567890123456", "val: [REDACTED]"),
            ("val: " + "ghs_1234567890123456", "val: [REDACTED]"),
            ("val: " + "ghr_1234567890123456", "val: [REDACTED]"),
            ("val: " + "github_pat_1234567890123456_extra", "val: [REDACTED]"),
            ("val: " + "GITHUB_PAT_1234567890123456", "val: [REDACTED]"),
            ("val: " + "sk-1234567890123456", "val: [REDACTED]"),
            ("val: " + "SK-abcdef1234567890_test", "val: [REDACTED]"),
            # Boundaries: word prefix should prevent matching
            ("prefix_" + "ghp_1234567890123456", "prefix_" + "ghp_1234567890123456"),
            # Too short (< 16 chars)
            ("val: " + "ghp_12345", "val: " + "ghp_12345"),
            ("val: " + "sk-12345", "val: " + "sk-12345"),
        ]
        for raw, expected in cases:
            py_res = _py_redact(raw)
            rust_res = redact(raw)
            self.assertEqual(py_res, expected)
            self.assertEqual(rust_res, expected)
            self.assertEqual(py_res, rust_res)

    def test_url_credentials_redaction_parity(self):
        cases = [
            "https://user:test_password@github.com/repo.git",
            "http://admin:test_secret123@127.0.0.1:8080/api/v1?query=test",
            "git clone https://alice:test_supersecret@gitlab.com/project.git",
            # No credentials should remain unchanged
            "https://github.com/user/repo",
            "http://localhost:3000/dashboard",
        ]
        for raw in cases:
            py_res = _py_redact(raw)
            rust_res = redact(raw)
            self.assertEqual(py_res, rust_res)
            self.assertNotIn("test_password", rust_res)
            self.assertNotIn("test_secret123", rust_res)
            self.assertNotIn("test_supersecret", rust_res)

    def test_bearer_token_redaction_parity(self):
        cases = [
            "Authorization: Bearer test_abcdef1234567890",
            "authorization: bearer test_1234567890123456",
            "bearer   test_token-with.special_chars-12345",
            # Too short
            "bearer short",
        ]
        for raw in cases:
            py_res = _py_redact(raw)
            rust_res = redact(raw)
            self.assertEqual(py_res, rust_res)

    def test_secret_assignment_redaction_parity(self):
        cases = [
            "password: test_secret_password",
            "passwd = test_secret_passwd",
            "secret := test_secret_val",
            "api_key = test_secret_key_12345",
            "api-key: test_secret_key_12345",
            "access_token: test_secret_access_tok",
            "access-token = test_secret_access_tok_2",
            "private_" + "key = test_secret_key_data",
            "private-" + "key: test_secret_key_data_2",
            "  export API_" + "KEY=\"test_secret_environment_key\"",
            "DATABASE_PASSWORD = 'test_super_secret_password'",
        ]
        for raw in cases:
            py_res = _py_redact(raw)
            rust_res = redact(raw)
            self.assertEqual(py_res, rust_res)
            self.assertNotIn("test_secret_password", rust_res)
            self.assertNotIn("test_super_secret_password", rust_res)

    def test_private_key_redaction_parity(self):
        cases = [
            "prefix\n" + "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEogIBAAKCAQEA0...\n-----END RSA PRIVATE KEY-----\nsuffix",
            "prefix text\n" + "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nkeydata\n-----END OPENSSH PRIVATE KEY-----\nsuffix",
            "-----BEGIN " + "EC PRIVATE KEY-----\nMHcCAQEE...\n-----END EC PRIVATE KEY-----",
        ]
        for raw in cases:
            py_res = _py_redact(raw)
            rust_res = redact(raw)
            self.assertEqual(py_res, rust_res)
            self.assertNotIn("MIIEog", rust_res)
            self.assertNotIn("MHcCA", rust_res)

    def test_crlf_and_multiline_parity(self):
        multiline_crlf = (
            "title: Project\r\n"
            "api_key: test_secret12345\r\n"
            "password = test_mypassword\r\n"
            "clean line\r\n"
        )
        self.assertEqual(_py_redact(multiline_crlf), redact(multiline_crlf))
        self.assertNotIn("test_secret12345", redact(multiline_crlf))
        self.assertNotIn("test_mypassword", redact(multiline_crlf))

    def test_unicode_and_adversarial_parity(self):
        adversarial = [
            "",
            "   \t\n",
            "Zażółć gęślą jaźń 🚀 🦀 🐍",
            "Chinese: 密码 = test_pwd\nJapanese: パスワード: test_pwd",
            "Special chars: $1 ${1} \\1 \\\\1 ? * + ( ) [ ] { } ^ $ |",
            "Normal text without any sensitive tokens or secrets.",
            ("ghp_" + "1234567890123456") * 10,
            "a" * 100_000,
        ]
        for text in adversarial:
            self.assertEqual(_py_redact(text), redact(text))

    def test_redact_batch_parity(self):
        batch = [
            "password: test_secret1",
            "clean text",
            "Authorization: Bearer test_1234567890abcdef12345",
            "https://user:test_pass@host.org/",
            "Zażółć gęślą jaźń",
        ]
        batch_res = redact_batch(batch)
        indiv_res = [redact(t) for t in batch]
        py_res = [_py_redact(t) for t in batch]
        self.assertEqual(batch_res, indiv_res)
        self.assertEqual(batch_res, py_res)


class TestRedactionAndSnapshotFallback(unittest.TestCase):
    """Verify fallback behavior when extension is absent or throws errors."""

    def test_redact_fallback_when_core_none(self):
        with patch.object(indexer, "_snapshot_core", None):
            result = redact("password: test_secret")
            self.assertEqual(result, "password: [REDACTED]")

            batch_res = redact_batch(["password: test_s1", "api_key = test_s2"])
            self.assertEqual(batch_res, ["password: [REDACTED]", "api_key = [REDACTED]"])

    def test_redact_fallback_on_exception(self):
        mock_core = MagicMock()
        mock_core.redact_text.side_effect = RuntimeError("Rust panic")
        mock_core.redact_batch.side_effect = RuntimeError("Rust panic")

        with patch.object(indexer, "_snapshot_core", mock_core):
            result = redact("password: test_secret")
            self.assertEqual(result, "password: [REDACTED]")

            batch_res = redact_batch(["password: test_s1"])
            self.assertEqual(batch_res, ["password: [REDACTED]"])

    def test_fleet_indexing_with_and_without_snapshot_matches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "fleet"
            repo = root / "org" / "repo1"
            repo.mkdir(parents=True)
            (repo / "README.md").write_text("# Project\npassword: test_secret123\n")
            (repo / "file.py").write_text("val = 'sk-1234567890123456'\n")

            import subprocess
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)

            # Index with Rust snapshot core
            db_fast = Path(tmpdir) / "fast.sqlite"
            summary_fast = indexer.index_fleet(db_fast, root)

            # Index with Python fallback (core = None)
            db_slow = Path(tmpdir) / "slow.sqlite"
            with patch.object(indexer, "_snapshot_core", None):
                summary_slow = indexer.index_fleet(db_slow, root)

            self.assertEqual(summary_fast["indexed"], 1)
            self.assertEqual(summary_slow["indexed"], 1)
            self.assertEqual(summary_fast["documents"], summary_slow["documents"])

            # Verify redaction took place in both
            import sqlite3
            for db_path in (db_fast, db_slow):
                with sqlite3.connect(db_path) as conn:
                    bodies = [row[0] for row in conn.execute("SELECT body FROM documents").fetchall()]
                    for body in bodies:
                        self.assertNotIn("test_secret123", body)
                        self.assertNotIn("1234567890123456", body)
                        self.assertIn("[REDACTED]", body)

    def test_snapshot_error_falls_back_to_python_acquire(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "fleet"
            repo = root / "org" / "repo2"
            repo.mkdir(parents=True)
            (repo / "README.md").write_text("# Project 2\n")

            import subprocess
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)

            mock_snap = MagicMock()
            mock_snap.errors = ["candidate_limit_exceeded"]

            mock_core = MagicMock()
            mock_core.snapshot_batch.return_value = [mock_snap]
            mock_core.redact_text.side_effect = lambda t: _py_redact(t)
            mock_core.redact_batch.side_effect = lambda ts: [_py_redact(t) for t in ts]

            db = Path(tmpdir) / "fallback.sqlite"
            with patch.object(indexer, "_snapshot_core", mock_core):
                summary = indexer.index_fleet(db, root)

            self.assertEqual(summary["indexed"], 1)
            self.assertEqual(summary["failed"], [])


if __name__ == "__main__":
    unittest.main()
