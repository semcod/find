# Ticket 031: optimize search query compilation and intent retrieval

- **ID**: ticket-031
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: optimize search query compilation and intent retrieval in `semcod/search`.
- Introduce database-scoped caching of project IDs in `subactor_search.search` to avoid full-table scans on every `ask()` call.
- Provide `clear_project_cache` helper for deterministic cache invalidation during testing and indexing.
- Implement fast substring pre-filtering in `subactor_search.intent_search` for lexical token matching before expensive JSON deserialization.
- Add regression and performance tests for cached project ID retrieval and lexical filtering.

## Acceptance criteria

- [x] AC-01: `ask()` avoids redundant full project ID scan on consecutive queries to the same database.
- [x] AC-02: `clear_project_cache` cleanly invalidates cached project identifiers.
- [x] AC-03: `intent_lexical_match` fast pre-filtering maintains exact semantic parity while reducing per-row JSON parsing overhead.
- [x] AC-04: All test suites pass and governance checks pass.

## Tracking boundary

Scoped strictly to `src/subactor_search/search.py`, `src/subactor_search/intent_search.py`, `tests/` and ticket documentation.
