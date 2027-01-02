# Ticket 095: Expose --version flag on dune CLI entry point

- **ID**: ticket-095
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2027-01-02

## Goal and scope

Resolve `wellman check` warning `PYTHON-DIST-002` on `src/dune/__main__.py` by exposing `-V` / `--version` via stdlib `argparse` while preserving exact legacy no-argument behavior and `tests/test_dune_compat.py` invariants (no relative imports, no extra `.py` modules in `src/dune/`). Also serves to qualify `semcod/find` protected `main` (`5b2e573`) after PR #126 through `onedev/local-verify` and independent `app/ifuri-validator-agent`.

## Acceptance criteria

- [x] AC-01: `dune --version` and `dune -V` (both in-process and via `python3 -I src/dune/__main__.py`) print `dune <version>` and exit `0`.
- [x] AC-02: No-argument invocation prints `Dune package is installed and working!` and exits `0`; `tests/test_dune_compat.py` stays green.
- [x] AC-03: Full `pytest -q` and `./project/governance-check.sh` pass with zero errors, and `PYTHON-DIST-002` is eliminated from `wellman check`.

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
