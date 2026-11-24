# Ticket 066: Enable coordination idleTakeover policy in governance manifest

- **ID**: ticket-066
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-11-24

## Goal and scope

Enable the canonical `wellmanifest/new-project` `coordination.idleTakeover` policy (`enabled: true`, `idleMinutes: 15`, `leaseMinutes: 120`) in `.governance/manifest.json` so expired/unresponsive ticket leases can be taken over cleanly via the declared change-lease CAS (`idle_takeover.py takeover`) without requiring manual owner intervention.

## Acceptance criteria

- [x] AC-01: `.governance/manifest.json` declares `coordination.idleTakeover` with `enabled: true`, `idleMinutes: 15`, `leaseMinutes: 120` within `governance_check.py` bounds.
- [x] AC-02: `./project/governance-check.sh` and `wellman check` pass with 0 errors.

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
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
