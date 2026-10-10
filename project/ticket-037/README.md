# Ticket 037: add pipeline plan validator topology verification and cross worktree snapshot discovery

- **ID**: ticket-037
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: add pipeline plan verification, topology and stage validation, and cross-worktree discovery of compiled Rust snapshot core.
- In `subactor_search.indexer`:
  - Enhance `_load_snapshot_core()` to check candidate paths including parent repository root when executing inside a `.worktrees/<name>` directory, ensuring linked worktrees automatically utilize compiled Rust acceleration.
- In `subactor_search.intent_search`:
  - Implement `validate_pipeline_plan(plan: dict) -> dict` under schema `subactor.pipeline/plan-validation/v1`:
    - Checks structural compliance with `subactor.pipeline/plan/v1`.
    - Detects circular dependencies and undefined dependency references (`depends_on`).
    - Validates data continuity (output-to-input type matching across connected steps).
    - Checks stage sequencing (flags regressions, e.g. `execute` -> `extract`).
    - Evaluates cumulative and peak effect level (`pure`, `read`, `write`, `controlled-effects`, `system-effects`).
- In `subactor_search.__main__`:
  - Add CLI `validate-plan` command accepting plan JSON from file or stdin.
  - Add `--validate` flag to `subactor-search toolchain` command to validate the resulting plan directly.
  - Add HTTP route `/pipeline/validate` for verifying plan payloads.
- In `subactor_search.mcp_server`:
  - Add `validate_pipeline_plan` tool to MCP server tools list and handlers.
- In `tests/`:
  - Add comprehensive unit tests in `tests/test_intent.py` for valid plans, cycle detection, broken dependencies, type mismatches, and CLI/HTTP/MCP interfaces.
  - Verify that `test_extension_loaded` in `tests/test_redaction.py` passes inside worktrees.
  - Add toolchain composition verification to `tests/intent_acceptance.py`.

## Acceptance criteria

- [x] AC-01: Cross-worktree discovery in `_load_snapshot_core()` successfully locates compiled `search_snapshot_core` from parent repository.
- [x] AC-02: `validate_pipeline_plan` validates topology, cycles, dependencies, stage ordering, and effect levels under `subactor.pipeline/plan-validation/v1`.
- [x] AC-03: CLI `validate-plan` and `--validate` flag in `toolchain` command operate cleanly.
- [x] AC-04: HTTP `/pipeline/validate` and MCP `validate_pipeline_plan` tool are fully functional with structured diagnostics.
- [x] AC-05: 100% test pass rate across pytest suite and `./project/governance-check.sh` reports 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.
