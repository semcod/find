# Ticket 081: Bind the Semcod Find acceptance analysis and index to the renamed owner (#86)

- **ID**: ticket-081
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-15

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under STARTER-035 and GitHub #86. Bind the Semcod Find acceptance analysis and index to the renamed owner (#86)

## Acceptance criteria

- [ ] AC-01: Follow the repository rename in ticket-080, preserving historical evidence and documenting verified Dune compatibility and public installation.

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
| Estimated effort | 47 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Delivery dependency

The allocator reserved this ticket on main at `6ad6c6e568695981aaf886d310276bbc75d91678`. PR #103
(`3895f9286105a5434f7de59c24af8a9e09ff1cca`) is the prerequisite for the documentation owner change.
Review the documentation diff against that branch while the dependency is open.
Publication to main requires the verified prerequisite and independent checks
on the resulting head and current main.
