# Ticket 001: Local project search

- **ID**: ticket-001
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-09-09

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: user requested creation of subactor/search and then GitHub publication with current-task testing.
Build a bounded local fleet index, cited DSL/NL answers, CLI and loopback HTTP.
Implementation actor: codex.

## Acceptance criteria

- [x] AC-01: Source-backed DSL/NL results, explicit missing/stale data and invalid syntax rejection.
- [x] AC-02: Local fleet query latency measured against 15 seconds.

- [x] AC-03: Current-task questions retrieve matching source descriptions with explicit snapshot limitations.
- [ ] AC-04: Push material implementation to GitHub through the applicable publication boundary.

Guide and evidence: docs/analysis/acceptance.md.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

Publication prerequisite: local standard adoption ticket-002 committed and integrated.
