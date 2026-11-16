# Ticket 059: Skip non-git artifacts and scratch directories during fleet discovery

- **ID**: ticket-059
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-11-16

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: User-authorized continuation (`kontynuuj,scalaj,testuj`) to diagnose, fix, test, publish, and verify autonomous fleet services, specifically resolving `subactor-search-index.service` failure on non-git `owner/artifacts` scratch directories exceeding the 20,000-file discovery budget.

## Goal and scope

1. **`src/subactor_search/indexer.py`**:
   - Introduce `NON_GIT_DISCOVERY_SKIP = SKIP | {"artifacts", "scratch"}` for non-git fleet directory discovery (`discover`) and non-git filesystem walks (`local_files`), without changing `SKIP` or `VERSION = "indexer/v4"` for Git-backed repositories or opt-in `search-intents.json` artifacts.
   - Preserve discovery of real Git repositories named `artifacts` or `scratch` when `.git` is present.

2. **`tests/test_search.py` and `tests/test_decision_adapter.py`**:
   - Verify that non-git `owner/artifacts` and `owner/scratch` directories (and `artifacts/` subdirectories inside non-git directories) are skipped during fleet discovery and filesystem walks, while Git repositories named `artifacts` are still indexed.
   - Mock `_try_import_subllm` directly in `tests/test_decision_adapter.py` so isolated CI and `wellman run` test environments without an external `subllm` checkout pass all unit tests deterministically.

## Acceptance criteria

- [x] AC-01: Non-git `owner/artifacts` and `owner/scratch` directories are excluded by `discover()` and pruned on refresh without failing `index_fleet` or `index_intents`.
- [x] AC-02: Real Git repositories named `artifacts` (with `.git`) continue to be discovered and indexed, and `SKIP` / `VERSION = "indexer/v4"` fingerprints for Git repositories remain unchanged.
- [x] AC-03: Regression test in `tests/test_search.py`, full unit test suite via enrolled `wellman run`, `./project/governance-check.sh`, and `wellman check` pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
