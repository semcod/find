# Ticket 050: test and harden cli entrypoint commands and mcp tool validations

- **ID**: ticket-050
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-10-11

## Goal and scope

Harden and provide exhaustive test coverage for the CLI entrypoint commands, HTTP server endpoints/security boundaries, and MCP tool argument validations:
1. **CLI Commands Testing & Hardening (`__main__.py`)**:
   - Test `extract-intent` console output formatting (human-readable symbols, stage, capabilities preview) and `--json` serialization.
   - Test `extract-intent` error reporting when no Python files or modules are found in the target directory (exit code 1).
   - Test `outdated` CLI command with `--summary`, `--toon`, and `--json` flags.
   - Test `status` and `benchmark` CLI commands and exit code on budget breach.
   - Test CLI exception handling: `ValueError` / `OSError` returning exit code 2 with JSON error, and `KeyboardInterrupt` returning exit code 130.
2. **HTTP Server Additional Endpoints & Security Checks (`__main__.py`)**:
   - Test `GET /outdated` endpoint with JSON and TOON (`fmt=toon`) responses.
   - Test `GET /projects` endpoint with custom `pattern` and `limit`.
   - Test `POST` security controls: rejection with 403 on non-local `Host` header or present `Origin` header.
   - Test `POST` rejection with 414 for oversized URLs (> 8192 characters).
3. **MCP Tool Argument Validations & TOON Formatting (`mcp_server.py`)**:
   - Test TOON serialization across MCP tools: `find_toolchain`, `diagnose_pipeline_gap`, `search_intents`, and `check_outdated_dependencies`.
   - Test validation errors and structured error output for `find_toolchain`, `diagnose_pipeline_gap`, `list_projects`, and `validate_pipeline_plan`.
   - Test protocol version negotiation fallback in MCP server.
4. **Outdated Dependencies Scanner Hardening (`outdated.py`)**:
   - Test `get_cache_file()` fallback when `XDG_CACHE_HOME` raises `OSError`.
   - Test `VersionCache.save()` exception tolerance.
5. **Verification**:
   - All tests pass with full suite execution and `GOV-PASS` governance check.

## Acceptance criteria

- [x] AC-01: CLI `extract-intent`, `outdated`, `status`, `benchmark`, and error handling are thoroughly tested.
- [x] AC-02: HTTP `/outdated`, `/projects`, and POST security controls (Host/Origin, URL length) are verified.
- [x] AC-03: MCP tools TOON formatting and parameter validation boundaries are tested.
- [x] AC-04: Outdated cache fallback and error resilience are tested.
- [x] AC-05: All tests pass and `./project/governance-check.sh` passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
