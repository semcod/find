"""Task lifecycle projection alongside checkout declarations.

Projections observe terminal receipts, active change leases, and worktree
states without assuming ownership, mutating worktrees, or modifying Planfile.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TICKET_ID_RE = re.compile(r"ticket-[0-9]{3,}")
TASK_STATUS_RE = re.compile(
    r"(?im)^-\s+\*\*(?:Status|Workflow state)\*\*:\s*([A-Za-z_-]+)\s*$"
)


def extract_ticket_id(path: str) -> str | None:
    """Extract canonical ticket ID like ticket-055 from path."""
    match = TICKET_ID_RE.search(path)
    return match.group(0) if match else None


def parse_declared_status(content: str) -> str:
    """Parse declared status or workflow state from ticket markdown."""
    if not content:
        return "unknown"
    match = TASK_STATUS_RE.search(content)
    if match:
        return match.group(1).upper()
    return "unknown"


def _safe_read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_file() and not path.is_symlink():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        pass
    return None


def _check_terminal_receipts(
    receipt_dirs: list[Path],
    project_id: str,
    ticket_id: str,
    head_sha: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    """Scan candidate directories for a matching terminal publication receipt.

    Returns (matching_receipt_data, conflict_detected).
    """
    matches = []
    repo_short = project_id.split("/")[-1] if "/" in project_id else project_id
    for rdir in receipt_dirs:
        if not rdir.is_dir():
            continue
        try:
            # Look for direct files or nested subdirectories
            candidates = list(rdir.glob(f"*{ticket_id}*.json")) + list(
                rdir.glob(f"*/{ticket_id}*.json")
            )
            for cand in candidates:
                data = _safe_read_json(cand)
                if not data or not isinstance(data, dict):
                    continue
                # Verify repository binding
                rec_repo = data.get("repository") or data.get("repositoryRef")
                if not rec_repo:
                    continue
                if rec_repo != project_id and rec_repo != repo_short:
                    continue
                # Verify ticket binding
                rec_ticket = data.get("ticket") or data.get("ticketId")
                if rec_ticket != ticket_id:
                    continue
                # Outcome / status check
                outcome = (data.get("outcome") or data.get("status") or "").lower()
                matches.append((cand, data, outcome))
        except OSError:
            continue

    if not matches:
        return None, False

    # Check for conflict among receipts
    merged_matches = [m for m in matches if m[2] == "merged"]
    if len(merged_matches) > 1:
        # Check if they point to different terminal commits
        terminal_shas = {
            m[1].get("terminalSha") or m[1].get("terminal_sha")
            for m in merged_matches
        }
        if len(terminal_shas) > 1 and None not in terminal_shas:
            return None, True  # Conflict detected

    if merged_matches:
        cand_path, rec_data, _ = merged_matches[0]
        # Check head_sha compatibility if specified
        rec_head = rec_data.get("headSha") or rec_data.get("head_sha")
        rec_term = rec_data.get("terminalSha") or rec_data.get("terminal_sha")
        if head_sha and rec_head and head_sha != rec_head and head_sha != rec_term:
            # Head mismatch indicates stale/conflict evidence
            return None, True
        return rec_data, False

    return None, False


def _check_active_leases(repo_path: Path, ticket_id: str) -> dict[str, Any] | None:
    """Check for active change lease in repo/.subactor/leases/."""
    leases_dir = repo_path / ".subactor" / "leases"
    if not leases_dir.is_dir():
        return None
    try:
        for cand in leases_dir.glob(f"*{ticket_id}*.json"):
            data = _safe_read_json(cand)
            if not data or not isinstance(data, dict):
                continue
            rec_ticket = data.get("ticketId") or data.get("ticket")
            if rec_ticket == ticket_id:
                phase = (data.get("phase") or "").lower()
                if phase in {"acquired", "in_progress", "active"}:
                    return data
    except OSError:
        pass
    return None


def resolve_task_lifecycle(
    repo_path: Path | str,
    project_id: str,
    ticket_path: str,
    content: str = "",
    head_sha: str | None = None,
    receipts_dirs: list[Path | str] | None = None,
) -> dict[str, Any]:
    """Reconcile declared task status against terminal receipts and active leases.

    Returns a structured projection separating declared status from observed lifecycle.
    """
    repo = Path(repo_path).resolve()
    ticket_id = extract_ticket_id(ticket_path) or "unknown"
    declared = parse_declared_status(content)
    now_iso = datetime.now(timezone.utc).isoformat()

    # Build list of receipt directories to inspect
    r_dirs: list[Path] = [repo / ".subactor" / "receipts"]
    user_home = Path.home()
    default_state_receipts = [
        user_home / ".local" / "state" / "subactor" / "validator-receipts",
        user_home / ".local" / "state" / "uri-reuse-20261031",
    ]
    for d in default_state_receipts:
        if d.is_dir():
            r_dirs.append(d)

    if receipts_dirs:
        for extra in receipts_dirs:
            p = Path(extra).resolve()
            if p not in r_dirs:
                r_dirs.append(p)

    receipt, conflict = _check_terminal_receipts(r_dirs, project_id, ticket_id, head_sha)
    if conflict:
        return {
            "ticket_id": ticket_id,
            "declared_status": declared,
            "observed_lifecycle": "unknown",
            "source": "conflict",
            "observed_at": now_iso,
            "head_sha": head_sha,
            "receipt_ref": None,
            "conflict": True,
        }

    if receipt:
        observed_head = (
            receipt.get("terminalSha")
            or receipt.get("terminal_sha")
            or receipt.get("headSha")
            or receipt.get("head_sha")
            or head_sha
        )
        receipt_ref = receipt.get("receiptRef") or receipt.get("receipt_ref")
        return {
            "ticket_id": ticket_id,
            "declared_status": declared,
            "observed_lifecycle": "merged",
            "source": "terminal_receipt",
            "observed_at": receipt.get("occurredAt")
            or receipt.get("completed_at")
            or now_iso,
            "head_sha": observed_head,
            "receipt_ref": receipt_ref,
            "conflict": False,
        }

    # Check for active lease
    lease = _check_active_leases(repo, ticket_id)
    if lease:
        return {
            "ticket_id": ticket_id,
            "declared_status": declared,
            "observed_lifecycle": "in_progress",
            "source": "active_lease",
            "observed_at": lease.get("issuedAt") or now_iso,
            "head_sha": lease.get("headSha") or head_sha,
            "receipt_ref": None,
            "conflict": False,
        }

    # Fallback: check declared state; if closed, treat as completed, otherwise unknown
    if declared in {"DONE", "CANCELLED", "MERGED"}:
        observed = "completed" if declared == "DONE" else declared.lower()
        source = "declared_closed"
    elif declared in {"IN_PROGRESS", "EDIT", "VALIDATION", "PUBLICATION"}:
        observed = "unknown"
        source = "declared_unverified"
    elif declared in {"PLAN", "BACKLOG", "BLOCKED"}:
        observed = declared.lower()
        source = "declared_unverified"
    else:
        observed = "unknown"
        source = "none"

    return {
        "ticket_id": ticket_id,
        "declared_status": declared,
        "observed_lifecycle": observed,
        "source": source,
        "observed_at": now_iso,
        "head_sha": head_sha,
        "receipt_ref": None,
        "conflict": False,
    }
