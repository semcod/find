# Ticket 010: Search discovery and coverage after Monag audit

- **ID**: ticket-010
- **Owner**: codex-monag-search
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-09-24

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: user requested continuation of the cross-repository Monag remediation plan and improvements to semcod/search. This is its bounded P00/P08 implementation slice. Parent documentation ticket: subactor/docs:209, local plan delivered and separate README publication reconciliation pending.

Fix legitimate Git repositories omitted because their names match content exclusions. Expose primary/linked/filesystem checkout provenance without deleting aliases. Summarize stale/error/bounded coverage over the whole index without presenting the last organization scan as fleet health. No dependencies, DB migration, shared README changes, runtime restart or deployment.

## Acceptance criteria

- [x] AC-01: Regression tests cover legitimate logs/worktrees/.github repositories, retained content exclusions, actual linked checkout provenance and cross-organization freshness/error accounting.
- [x] AC-02: Required test suite and scoped governance pass; live diagnostic canary uses an isolated index and preserves the shared runtime database.

- [ ] AC-03: Protected publication uses the semcod/search profile, exact-head OneDev/Validator evidence and a real merge receipt.

## Follow-up candidates

Canonical remote identity and explicit alias grouping; read-only SQLite ticket summaries; structured acquisition error classes and partial discovery coverage; scheduled heartbeat and protected deployment. These remain separate tasks, not completed by this patch.

## Validation and delivery

34 pytest tests and 7 subtests passed with the managed governance gate (0 errors, 0 warnings). Regression-first baseline: 5 new cases failed before the fix. An isolated live index discovered all 59 Wellmanifest repositories, including logs/worktrees; no acquisition failures. Eight benchmark queries took at most 7.117 ms on that canary (not a full-fleet performance claim). MCP index_status readback includes the new coverage. Existing shared index was read only: 910 entries, 504 stale, 3 refresh errors at observation. No runtime install or shared reindex has been performed.

API additions: coverage.checkout.kind is primary / linked-worktree / filesystem / unknown, with git_common_dir when observed. status reports fresh/stale, refresh_errors, with_skipped_files, with_gaps and checkout_kinds for all stored entries; last_scan_root identifies the latest scan root. Legacy entries stay unknown until reindexed. No automatic remote alias grouping is claimed.

Publication is the next delivery step under the user's continuation and workspace delivery policy. Preserve unknown uv.lock in the primary checkout. The earlier README scope proposal was removed after allocator ownership validation; only the admitted three source/test paths and this ticket are changed.

Protected publication preflight returned PUBLICATION_PROFILE_MISSING for semcod/search on the deployed, pinned Validator registry. This is a P07 handoff: establish the protected semcod/search profile and corresponding OneDev evidence after the organization transfer. Do not use the old subactor/search alias to bypass the missing profile. Source changes and draft review remain distinguishable from trusted approval, merge and deployment.
