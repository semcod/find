# Ticket 004: Adopt wellmanifest/new-project 0.20.25

- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-09-12

SESSION_EXECUTION_AUTHORIZATION: adopt, test, push and protected merge, requested by the owner on 2026-09-12.

## Goal and scope

This repository pinned `0.20.19` (`3e95fa28`). The current published release is
`0.20.25` (`d54878a1`), which fixes a defect affecting every adopter that runs
Python 3.10: `scripts/agent_host_check.py` imported `tomllib` at module scope,
`governance_check.py` reported the resulting `ImportError` as a missing managed
validator (`GOV-SYNC-001`), and because `GOV-PACKAGING-003` binds the gate to
the test lifecycle, the session aborted. Found and fixed while adopting the
standard in `semcod/planfile`: wellmanifest/new-project#325 (fix), #326
(release 0.20.25).

The adoption advances 24 managed governance files plus the regenerated lock and
realigns the `[tool.wellmanifest]` pin in `pyproject.toml` with it
(`GOV-PACKAGING-002` compares them). Those instance files and `pyproject.toml`
are shared contract paths, so the ticket runs in the `integration` workstream,
which already owns them here.

Out of scope: any source, test or behaviour change in this service.

## Acceptance criteria

- [ ] AC-01: `goal governance adopt --source-revision d54878a… --check` reports no drift.
- [ ] AC-02: `./project/governance-check.sh --base origin/main --head HEAD --actor agent` passes.
- [ ] AC-03: The existing test suite still passes (no source change).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
