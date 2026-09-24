# Ticket 016: Legacy NL and scoped retrieval fixes

- **ID**: ticket-016
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION

SESSION_EXECUTION_AUTHORIZATION: user requested continuing repairs and merging. Addresses Search issues14/15, with existing intent search preserved.

## Acceptance criteria

- [x] AC-01: Generic technical words and stop words do not select repository aliases; explicit IDs and meaningful aliases remain usable.
- [x] AC-02: Scoped FTS and deferred excerpts retain filters, ranking, citations and one snapshot; real before/after measurements recorded.
- [ ] AC-03: Full tests and governance pass; stale index refreshed with genuine acquisition failures identified; protected publication completes.

## Validation and operational continuation

47 tests and 47 subtests pass with managed governance. Ranking parity covers authority tiers, exact and wildcard scopes, tokenizer collisions, ties and snapshot consistency across concurrent refresh.

Before: exact-project tests and fleet-wide tests exceeded the 12-second deadline. Three-run medians after: exact-project tests 367.711 ms; autogrammar architecture 692.408 ms; sqlite 85.027 ms; fleet tests 385.398 ms. Filesystem cache and concurrent host load were not controlled.

Full fleet refresh is in progress; the existing timer is paused to avoid concurrent writers. Three deployment directories have invalid Git metadata and must retain stale evidence with git_metadata_unavailable diagnostics; no unknown worktree is repaired or removed. Final refresh and deployment evidence will be recorded in the canonical acceptance report after protected source publication.
