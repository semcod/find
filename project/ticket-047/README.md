# Ticket 047: expose code intent extraction via mcp tool http endpoint and toon formatter

- **ID**: ticket-047
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Expose on-the-fly code intent extraction across all client interfaces with single-file support and compact TOON serialization:
1. **Single File Support & TOON Formatter (`intent_code.py`)**:
   - Update `_collect_py_files` to directly accept a single Python source file path (`.py`).
   - Implement `format_code_intents_toon(result)` formatting extracted CQRS code intents into token-efficient TOON representation (`subactor.search/code-intents/v1`).
2. **CLI Output Formatting (`__main__.py`)**:
   - Wire `--toon` flag in `extract-intent` command to output compact TOON representation via `format_code_intents_toon`.
3. **HTTP Server API (`__main__.py`)**:
   - Add `GET /intent/extract?path=...&format=json|toon` endpoint allowing remote inspection and extraction of code intents on demand.
4. **MCP Tool Integration (`mcp_server.py`)**:
   - Register `extract_code_intents` tool in MCP schema with `path` and `format` arguments.
   - Dispatch tool execution, returning structured JSON or compact TOON output.
5. **Verification**:
   - Unit and integration tests covering single-file extraction, TOON serialization, CLI `--toon` flag, HTTP `/intent/extract` endpoint, and MCP `extract_code_intents` tool.

## Acceptance criteria

- [x] AC-01: `extract_project_code_intents()` extracts intents from single Python source files as well as full repository directories.
- [x] AC-02: `format_code_intents_toon()` serializes code intents matching `subactor.search/code-intents/v1`.
- [x] AC-03: `subactor-search extract-intent <path> --toon` produces valid TOON output.
- [x] AC-04: HTTP `GET /intent/extract?path=...` returns extracted intents in JSON and TOON formats.
- [x] AC-05: MCP tool `extract_code_intents` executes on-the-fly AST analysis and returns structured content.
- [x] AC-06: All test suites pass (163 passed) and governance check passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
