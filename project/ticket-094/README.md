# Ticket 094: Split CLI dispatch and intent schema adapters

- **ID**: ticket-094
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-02

## Goal and scope

PLF-26083, semcod/find#119. SESSION_EXECUTION_AUTHORIZATION follows the owner request to continue the Planfile backlog.

Separate command parsing, dispatch and document adapters while preserving public behavior.

## Acceptance criteria

- [x] AC-01: Keep CLI output, exit codes, document precedence and gap handling stable.
- [x] AC-02: Run the full Find suite and governance check.

Compared with 6eaab9d using 180 documents and 96 CLI calls with deterministic backends. All results matched. With ApiFit and the Rust extension, 240 tests passed offline. The only skipped test passed separately against the local inference gateway.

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
| Estimated effort | 62 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
