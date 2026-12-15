# Ticket 079: Bind documentation, deployment and required checks to Semcod Find (#86)

- **ID**: ticket-079
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-15

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under STARTER-035 and GitHub #86. Bind documentation, deployment and required checks to Semcod Find (#86)

## Acceptance criteria

- [ ] AC-01: Change only repository identities and keep verification checks and pinned policy hashes intact.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 58 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

The repository identity gate requires .governance/required-checks.json to match the current origin. Publish documentation and deployment first. Follow up under the renamed identity for the check instance.
