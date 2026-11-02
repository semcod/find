"""Tests for task lifecycle projection alongside declared statuses."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from subactor_search.indexer import index_fleet
from subactor_search.search import ask
from subactor_search.task_lifecycle import (
    extract_ticket_id,
    parse_declared_status,
    resolve_task_lifecycle,
)


def test_extract_ticket_id():
    assert extract_ticket_id("project/ticket-055/README.md") == "ticket-055"
    assert extract_ticket_id("project/ticket-1234/intent.json") == "ticket-1234"
    assert extract_ticket_id("docs/overview.md") is None


def test_parse_declared_status():
    doc1 = "# Ticket 001\n\n- **Status**: IN_PROGRESS\n- **Workflow state**: EDIT\n"
    assert parse_declared_status(doc1) == "IN_PROGRESS"

    doc2 = "# Ticket 002\n\n- **Status**: BLOCKED\n"
    assert parse_declared_status(doc2) == "BLOCKED"

    doc3 = "# Ticket 003\n\n- **Workflow state**: EDIT\n"
    assert parse_declared_status(doc3) == "EDIT"

    doc4 = "# Ticket 004\n\nNo status line here\n"
    assert parse_declared_status(doc4) == "unknown"


def test_resolve_task_lifecycle_with_matching_receipt(tmp_path: Path):
    repo = tmp_path / "my-repo"
    repo.mkdir()
    receipts_dir = repo / ".subactor" / "receipts"
    receipts_dir.mkdir(parents=True)

    # Valid terminal receipt for ticket-042
    receipt_data = {
        "repository": "test-org/my-repo",
        "ticket": "ticket-042",
        "outcome": "merged",
        "headSha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "terminalSha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        "occurredAt": "2026-11-01T12:00:00Z",
        "receiptRef": "receipt:github-pr:test-org/my-repo:42",
    }
    (receipts_dir / "ticket-042-merged.json").write_text(
        json.dumps(receipt_data), encoding="utf-8"
    )

    ticket_doc = "# Ticket 042\n- **Status**: IN_PROGRESS\n"
    res = resolve_task_lifecycle(
        repo_path=repo,
        project_id="test-org/my-repo",
        ticket_path="project/ticket-042/README.md",
        content=ticket_doc,
        head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        receipts_dirs=[receipts_dir],
    )

    assert res["ticket_id"] == "ticket-042"
    assert res["declared_status"] == "IN_PROGRESS"
    assert res["observed_lifecycle"] == "merged"
    assert res["source"] == "terminal_receipt"
    assert res["head_sha"] == "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    assert res["conflict"] is False


def test_resolve_task_lifecycle_with_receipt_mismatch_and_conflict(tmp_path: Path):
    repo = tmp_path / "my-repo"
    repo.mkdir()
    receipts_dir = repo / ".subactor" / "receipts"
    receipts_dir.mkdir(parents=True)

    # Receipt with mismatched head sha -> indicates conflict / stale
    receipt_data = {
        "repository": "test-org/my-repo",
        "ticket": "ticket-043",
        "outcome": "merged",
        "headSha": "1111111111111111111111111111111111111111",
        "terminalSha": "2222222222222222222222222222222222222222",
    }
    (receipts_dir / "ticket-043-receipt.json").write_text(
        json.dumps(receipt_data), encoding="utf-8"
    )

    ticket_doc = "# Ticket 043\n- **Status**: IN_PROGRESS\n"
    res = resolve_task_lifecycle(
        repo_path=repo,
        project_id="test-org/my-repo",
        ticket_path="project/ticket-043/README.md",
        content=ticket_doc,
        head_sha="3333333333333333333333333333333333333333",  # Mismatch
        receipts_dirs=[receipts_dir],
    )

    assert res["ticket_id"] == "ticket-043"
    assert res["declared_status"] == "IN_PROGRESS"
    assert res["observed_lifecycle"] == "unknown"
    assert res["conflict"] is True


def test_resolve_task_lifecycle_with_active_lease(tmp_path: Path):
    repo = tmp_path / "lease-repo"
    repo.mkdir()
    leases_dir = repo / ".subactor" / "leases"
    leases_dir.mkdir(parents=True)

    lease_data = {
        "schema": "wellmanifest.change-lease/v1",
        "ticketId": "ticket-099",
        "phase": "acquired",
        "issuedAt": "2026-11-02T10:00:00Z",
        "headSha": "4444444444444444444444444444444444444444",
    }
    (leases_dir / "ticket-099--test.json").write_text(
        json.dumps(lease_data), encoding="utf-8"
    )

    ticket_doc = "# Ticket 099\n- **Status**: IN_PROGRESS\n"
    res = resolve_task_lifecycle(
        repo_path=repo,
        project_id="test-org/lease-repo",
        ticket_path="project/ticket-099/README.md",
        content=ticket_doc,
        head_sha="4444444444444444444444444444444444444444",
    )

    assert res["ticket_id"] == "ticket-099"
    assert res["declared_status"] == "IN_PROGRESS"
    assert res["observed_lifecycle"] == "in_progress"
    assert res["source"] == "active_lease"
    assert res["conflict"] is False


def test_resolve_task_lifecycle_no_evidence_fallback(tmp_path: Path):
    repo = tmp_path / "plain-repo"
    repo.mkdir()

    ticket_doc = "# Ticket 101\n- **Status**: IN_PROGRESS\n"
    res = resolve_task_lifecycle(
        repo_path=repo,
        project_id="test-org/plain-repo",
        ticket_path="project/ticket-101/README.md",
        content=ticket_doc,
    )

    assert res["ticket_id"] == "ticket-101"
    assert res["declared_status"] == "IN_PROGRESS"
    assert res["observed_lifecycle"] == "unknown"
    assert res["source"] == "declared_unverified"


def test_ask_task_lifecycle_integration(tmp_path: Path):
    root = tmp_path / "fleet"
    root.mkdir()
    repo = root / "paxlet-com" / "sample-proj"
    repo.mkdir(parents=True)

    # Git init
    import subprocess
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)

    (repo / "README.md").write_text("# Sample project", encoding="utf-8")
    (repo / "project").mkdir()
    ticket_dir = repo / "project" / "ticket-010"
    ticket_dir.mkdir()
    ticket_file = ticket_dir / "README.md"
    ticket_file.write_text("# Ticket 010\n\n- **Status**: IN_PROGRESS\n\nImplement feature xyz.\n", encoding="utf-8")

    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    commit_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

    # Add terminal receipt showing it was merged at this commit
    receipts_dir = repo / ".subactor" / "receipts"
    receipts_dir.mkdir(parents=True)
    (receipts_dir / "ticket-010.json").write_text(
        json.dumps({
            "repository": "paxlet-com/sample-proj",
            "ticket": "ticket-010",
            "outcome": "merged",
            "headSha": "5555555555555555555555555555555555555555",
            "terminalSha": commit_sha,
        }),
        encoding="utf-8",
    )

    # Index
    db_path = tmp_path / "search.db"
    index_fleet(db_path, root)

    # Search for the ticket
    res = ask(db_path, "project:paxlet-com/sample-proj text:xyz", resolve_lifecycle=True)
    assert res["status"] == "ok"
    assert len(res["evidence"]) == 1
    ev = res["evidence"][0]
    assert ev["kind"] == "task"
    assert "lifecycle" in ev
    lc = ev["lifecycle"]
    assert lc["ticket_id"] == "ticket-010"
    assert lc["declared_status"] == "IN_PROGRESS"
    assert lc["observed_lifecycle"] == "merged"
    assert lc["source"] == "terminal_receipt"

    # Verify answer formatting contains both declared and observed
    assert "declared: IN_PROGRESS" in res["answer"]
    assert "observed: merged" in res["answer"]


def test_search_and_lifecycle_is_read_only(tmp_path: Path):
    repo = tmp_path / "ro-repo"
    repo.mkdir()
    ticket_doc = "# Ticket 077\n- **Status**: BLOCKED\n"

    # Snapshot directory contents before
    before_files = set(repo.rglob("*"))
    resolve_task_lifecycle(
        repo_path=repo,
        project_id="test/ro-repo",
        ticket_path="project/ticket-077/README.md",
        content=ticket_doc,
    )
    after_files = set(repo.rglob("*"))
    assert before_files == after_files
