# Ticket 088: Split pipeline simulation batching into helpers

- **ID**: ticket-088
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under the GitEv refactoring program wave C. Continue simulate_pipeline_execution extraction: move level graph, batch setup, batching and metrics/critical path into private helpers.

## Acceptance criteria

- [x] AC-01: simulate_pipeline_execution delegates graph/batch/metrics computation to helpers and drops to 54 lines.
- [x] AC-02: Relevant Find tests pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
