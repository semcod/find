# Ticket 006: Add a bounded MCP server for local project search

- **ID**: ticket-006
- **Owner**: codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-09-15

## Goal and scope

`SESSION_EXECUTION_AUTHORIZATION`: the user requested checking whether
`subactor/search` has an MCP server and building one when absent. Add a
read-only stdio MCP adapter over the existing cited search, project-map and
status operations. Keep source repositories and the private SQLite index
read-only; do not add runtime dependencies or execution tools.

## Acceptance criteria

- [x] AC-01: The existing repository exposes CLI and loopback HTTP only; no MCP
      implementation or dependency is present.
- [x] AC-02: A newline-delimited JSON-RPC stdio server implements initialize,
      tools/list and tools/call for bounded search, project listing and index
      status, with structured results and fail-safe tool errors.
- [x] AC-03: Protocol, bounds, error and read-only behavior are covered by
      `tests/test_mcp.py`; `27 passed, 7 subtests passed`, `GOV-PASS`, and a
      real CLI stdio probe passed against the 848-project local index.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

Usage after implementation:

    PYTHONPATH=src python3 -m subactor_search mcp

The server reads MCP messages from stdin and writes only JSON-RPC responses to
stdout. Logs and diagnostics, if added later, belong on stderr.
