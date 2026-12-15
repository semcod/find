# Ticket 074: Keep the Dune Python API and CLI in the Semcod find upgrade (#86)

- **ID**: ticket-074
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-15

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under STARTER-035 and GitHub #86. The latest operator decision supersedes the older Dune retirement note and requires a compatible release. Import the verified published modules, preserve the Apache license, correct sibling imports and declare dependencies at release. Keep the Dune Python API and CLI in the Semcod find upgrade (#86)

## Acceptance criteria

- [ ] AC-01: Preserve the ten Dune modules and public imports from find 0.1.62 under the explicit compatibility decision. Verify real installation and the dune command with the release package.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Provenance

The compatibility sources come from the operator's published find 0.1.62 wheel, SHA-256
`baeeac46877e6c7f404527f79f049e7127bdc384404cb00a32b60ac8b29b3dfd`.
Its bundled Apache-2.0 LICENSE is byte-identical to this repository's license.
The wheel metadata labels it MIT. The original author requested continuation.
Preserve the public Dune classes and command, correct relative imports, use
standard logging, and read the installed distribution version. Packaging
dependencies and entry points belong to the subsequent manifest ticket.
