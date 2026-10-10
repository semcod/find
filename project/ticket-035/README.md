# Ticket 035: add pipeline stages classification and toolchain composition search

- **ID**: ticket-035
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: add pipeline stages classification (extract → validate → generate → execute) and toolchain composition search across the fleet.
- Add `stage` to `QUERY_FIELDS` in `subactor_search.intent_query`.
- Define pipeline stage classification mapping capabilities to standard stages (`extract`, `validate`, `generate`, `execute`).
- Support `stage:` filtering in `subactor_search.intent_search` (exact and glob matches).
- In `subactor_search.intent_adapters`, attach inferred or declared pipeline `stage` to indexed records.
- Implement `find_toolchains(db_path, input_type, output_type, max_depth=2)` in `subactor_search.intent_search` to discover multi-step toolchains connecting inputs to outputs across repositories.
- Expose `toolchain` in CLI (`subactor-search toolchain --input X --output Y [--toon] [--json]`), HTTP (`GET /toolchain?input=...&output=...&format=...`), and MCP server tool (`find_toolchain`).
- Add tests in `tests/test_intent.py` verifying stage filtering, toolchain discovery, and interfaces.

## Acceptance criteria

- [x] AC-01: `stage:` filter is parsed, validated, and applied in intent queries (DSL, URI, NL).
- [x] AC-02: Pipeline stages (`extract`, `validate`, `generate`, `execute`) are correctly mapped and projected onto records.
- [x] AC-03: `find_toolchains` traverses SQLite I/O graphs and finds direct (1-step) and multi-step (2-step) composition paths.
- [x] AC-04: CLI, HTTP, and MCP interfaces support toolchain querying and TOON/JSON formats.
- [x] AC-05: Full test suite passes and `./project/governance-check.sh` reports 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.
