# Ticket 064: Expose the Semcod project search as python -m find

- **ID**: ticket-064
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-11-21
- **Authorization**: SESSION_EXECUTION_AUTHORIZATION for STARTER-035, Semcod search only.


## Goal and scope

Expose the existing fleet search under the Python name find. Preserve the indexed evidence format and the legacy subactor_search API.

## Acceptance criteria

- [x] AC-01: python -m find and find.ask return the same cited project evidence as the existing interface. The package metadata transition follows STARTER-035.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
