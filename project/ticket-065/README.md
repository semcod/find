# Ticket 065: Identify the Semcod search invocation in CLI help and update notices

- **ID**: ticket-065
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-11-21
- **Authorization**: SESSION_EXECUTION_AUTHORIZATION for the Semcod search CLI migration in STARTER-035.
- **Delivery**: Operator requested a pull request for protected review.

## Goal and scope

Make module help show the command the user invoked. Identify which installed distribution supplies the Semcod CLI before checking for updates.

## Acceptance criteria

- [x] AC-01: Module help uses `python -m find`, the existing CLI keeps its name, and update checks select the Semcod distribution even when the older Dune package is installed.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | L |
| Estimated effort | 61 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
