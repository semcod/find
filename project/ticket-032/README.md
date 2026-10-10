# Ticket 032: accelerate intent index acquisition with snapshot core

- **ID**: ticket-032
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: accelerate intent index acquisition with search snapshot core in `semcod/search`.
- Integrate `_snapshot_core` (`search_snapshot_core`) into `subactor_search.intent_index` to batch-acquire repository HEAD metadata.
- Avoid hundreds of sequential `git rev-parse` subprocesses during `index_intents`.
- Fall back cleanly to git subprocesses when `_snapshot_core` is unavailable or errors out.
- Add regression coverage in tests.

## Acceptance criteria

- [x] AC-01: `acquire_intents` utilizes snapshot HEAD when `snapshot` is provided.
- [x] AC-02: `index_intents` batch-acquires snapshots with `snapshot_batch` when snapshot core is loaded.
- [x] AC-03: Graceful fallback to subprocess git rev-parse when snapshot is missing or invalid.
- [x] AC-04: Test suites pass and governance checks pass.

## Tracking boundary

Scoped strictly to `src/subactor_search/intent_index.py`, `tests/` and ticket documentation.
