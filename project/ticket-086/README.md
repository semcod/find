# Ticket 086: Split pipeline plan validation into helpers

- **ID**: ticket-086
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under the GitEv refactoring program wave C. validate_pipeline_plan and simulate_pipeline_execution are large hotspots; deterministic extraction moves early validation returns and critical-path reconstruction into private helpers.

## Acceptance criteria

- [x] AC-01: validate_pipeline_plan delegates not-dict, steps-type and empty-steps early returns; simulate_pipeline_execution delegates validation failure and critical-path reconstruction.
- [x] AC-02: Relevant Find tests pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
