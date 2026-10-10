# Ticket 033: support domain filtering in intent search and adopt sumd descriptors

- **ID**: ticket-033
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: support domain filtering in intent search and adopt SUMD structured descriptors across the indexing pipeline.
- Add `domain` field to `IntentQuery` and `QUERY_FIELDS` in `subactor_search.intent_query`.
- Support `domain:` filtering in `subactor_search.intent_search` using `json_extract(c.body, '$.domain') GLOB ?`.
- Add `SUMD.md` and `sumd.md` (and `docs/SUMD.md`, `docs/sumd.md`) to report paths and important files in `subactor_search.indexer`.
- Add `SUMD.md` and `sumd.md` to `SOURCES` in `subactor_search.intent_index` and parse structured Markdown sections in `subactor_search.intent_adapters`.
- Add test coverage for domain-filtered intent retrieval and SUMD descriptor adoption.

## Acceptance criteria

- [x] AC-01: `IntentQuery` parses and validates `domain:` in DSL and URI modes.
- [x] AC-02: `search_intents` accurately filters records by domain using exact match and glob patterns.
- [x] AC-03: `SUMD.md` is discovered, indexed, and processed as an intent descriptor source.
- [x] AC-04: Test suites and governance checks pass with 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/` and `tests/` within allowed paths.
