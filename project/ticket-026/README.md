# Ticket 026: Preserve operation contracts and lexical retrieval

- **ID**: ticket-026
- **Owner**: codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION

SESSION_EXECUTION_AUTHORIZATION: continuation, fixes and protected publication. Bounded STARTER-029 / GitHub #38 slice.

- [x] AC-01: Structurally admitted operations survive unmapped descriptions and retain URI and declared I/O.
- [x] AC-02: Explicit bounded text DSL/URI finds description/URI tokens with deterministic lexical provenance and exact same-record filters.
- [x] AC-03: Multiple distinct operations in a project remain discoverable; existing capability semantics remain compatible.
- [x] AC-04: Query validation and CLI/HTTP/MCP regressions pass; real producer canary reproduces then fixes 0/4.
- [ ] AC-05: Full checks and independent exact-head publication.

## Query contract

Use `text:uppercase`, `text:word-count`, or `text:svg-to-png io:declared input:object effect:write`. All distinct normalized tokens must appear in the same operation description or URI. Hyphenated operation identifiers remain whole tokens, retaining the difference between `svg-to-png` and `png-to-svg`. Existing capability queries retain their conjunction and project grouping; optional text adds another required predicate. Lexical catalog queries return distinct operation URIs per project, bounded by the existing limit of 20.

The text field is bounded to 300 characters and 16 distinct tokens and rejects control characters; DSL and canonical URI roundtrip through the same validator used by CLI, HTTP and MCP. Unsupported NL still fails explicitly. This slice adds no general NL translation, embeddings or LLM reranker. Lexical evidence does not prove semantic equivalence or runtime correctness. Normalized descriptions are bounded existing projections, and broad lexical retrieval scans admitted records; wider fleet latency remains to be measured.

## Validation

Regression-first immutable base: 9 failures and 1 pass reproduce operation loss and absent text query support. Final complete suite: 95 passed, 1 optional Rust test skipped, 178 subtests passed; governance 0 errors/warnings. Actual NLPBridge catalog canary refreshes the old 0-record snapshot into 4 records, finds 4/4 operations via explicit lexical identity queries, rejects the negative effect filter, and reuses the unchanged snapshot. One four-operation catalog warm p95: 6.719 ms, not a general NL benchmark. Independent protected review/merge remains pending and must bind this exact head.
