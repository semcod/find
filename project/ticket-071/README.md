# Ticket 071: Expose --version flag in subactor-search CLI (#93)

- **ID**: ticket-071
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Resolve `PYTHON-DIST-002` (`wellmanifest/python`) in `semcod/search` (`#93`) by exposing `--version`/`-V` in `src/subactor_search/__main__.py` and adding `tests/test_cli_version.py` under the `application` workstream.

## Acceptance criteria

- [x] AC-01: `subactor-search` exposes `--version` and `-V` flags and passes `tests/test_cli_version.py`.
- [x] AC-02: `wellman.python_pack_checker.check_python_pack` reports 0 `PYTHON-DIST-002` findings and governance checks pass (`GOV-PASS`).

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
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
