# Ticket 070: Add goal.yaml for governed Python release lifecycle

- **ID**: ticket-070
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Add canonical `goal.yaml` declaring `versioning.files` (`VERSION`, `pyproject.toml:version`), `governance.delivery.require_goal_a: true`, and `strategies.python` publishing configuration to satisfy `wellmanifest/python` `PYTHON-GOAL-001`. Linked GitHub issue: `semcod/search#91`.

## Acceptance criteria

- [x] AC-01: `goal.yaml` passes `wellman.python_pack_checker.check_python_pack` with zero `PYTHON-GOAL-*` findings.
- [x] AC-02: `./project/governance-check.sh` passes cleanly (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 48 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
