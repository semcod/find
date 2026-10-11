# Ticket 046: support limit parameter across intent search cli mcp and http interfaces

- **ID**: ticket-046
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Support the `--limit` / `limit` parameter across all intent search entrypoints to match the existing query search behavior:
1. **Core Library (`intent_search.py`)**:
   - Add optional `limit=None` parameter to `search_intents(db_path, text, mode='auto', io=None, rerank=None, rerank_fn=None, limit=None)`.
   - Validate `limit` bounds (must be integer 1..50; reject negative, zero, >50, or non-integer values with `ValueError`).
   - Propagate `limit` to `query.limit`, candidate pool collection, toolchain discovery, and final ranking slice.
2. **CLI (`__main__.py`)**:
   - Add `--limit` flag (type=int, default=None, help="Max results (1..50)") to `subactor-search intent` subparser.
   - Pass `args.limit` to `search_intents` in intent command execution.
3. **HTTP API Server (`__main__.py`)**:
   - Parse `limit` parameter from URL query string in `/intent` GET endpoint and pass to `search_intents`.
4. **MCP Server (`mcp_server.py`)**:
   - Add `limit` property (integer, minimum: 1, maximum: 50) to `search_intents` and `search_projects` tool inputSchemas.
   - Validate and dispatch `limit` parameter to `search_intents` and `ask`.
5. **Verification**:
   - Comprehensive unit and integration tests in `tests/test_search_improvements.py` and `tests/test_mcp.py`.

## Acceptance criteria

- [x] AC-01: `search_intents()` accepts `limit` parameter and enforces 1..50 bounds validation.
- [x] AC-02: `subactor-search intent --limit N` CLI flag restricts returned matches to N results.
- [x] AC-03: HTTP `/intent?q=...&limit=N` endpoint respects limit.
- [x] AC-04: MCP `search_intents` and `search_projects` accept and enforce `limit`.
- [x] AC-05: Test suite passes with 100% success (161 passed) and governance check passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
