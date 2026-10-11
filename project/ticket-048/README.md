# Ticket 048: support role and stage filtering on code intent extraction across cli mcp and http

- **ID**: ticket-048
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Support role and stage filtering on code intent extraction across all client interfaces and add comprehensive AST fallback verification:
1. **Filtering in Intent Extraction (`intent_code.py`)**:
   - Add `role` (`command`, `query`, `orchestrator`, or custom) and `stage` parameter filtering to code intent extraction and conversion.
   - Filter records in `format_code_intents_toon` and output structures when filters are supplied.
2. **CLI Filtering Flags (`__main__.py`)**:
   - Add `--role` and `--stage` flags to `subactor-search extract-intent`.
3. **HTTP Server API Filtering (`__main__.py`)**:
   - Support query parameters `role` and `stage` in `GET /intent/extract?path=...&role=...&stage=...`.
4. **MCP Tool Parameter Filtering (`mcp_server.py`)**:
   - Add `role` and `stage` properties to `extract_code_intents` tool schema and pass to extractor.
5. **AST Fallback & Unit Verification**:
   - Provide complete unit testing for AST fallback functions (`_classify_cqrs_role`, `_detect_side_effects`, `_ast_extract_module`) when code2schema is unavailable or raises errors.
   - Test role/stage filtering across CLI, HTTP, and MCP interfaces.
   - All tests pass with governance check `GOV-PASS`.

## Acceptance criteria

- [x] AC-01: `extract_code_intents` and adapters filter records by `role` and `stage`.
- [x] AC-02: CLI `subactor-search extract-intent --role ... --stage ...` filters output accordingly.
- [x] AC-03: HTTP `GET /intent/extract` accepts `role` and `stage` query parameters.
- [x] AC-04: MCP tool `extract_code_intents` accepts `role` and `stage` filter arguments.
- [x] AC-05: AST fallback extraction and helper functions are verified and achieve high test coverage.
- [x] AC-06: All test suites pass with governance check `GOV-PASS`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
