# Ticket 007: Adopt wellmanifest/new-project 0.20.32

- **ID**: ticket-007
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-09-19

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: adopt, test, push and protected merge of wellmanifest/new-project 0.20.32 in subactor/search.

Adopt published standard `0.20.32` (`b6ba9c21a65a6a5648ecf904b64c3b75295e136f`), replacing `0.20.25` (`d54878a105a20d84dd554f205bc177dcacc8730a`).

## Acceptance criteria

- [x] AC-01: Adopt standard revision `b6ba9c21a65a6a5648ecf904b64c3b75295e136f`, regenerating lock and package manifests.
- [x] AC-02: Synchronize `[tool.wellmanifest]` in `pyproject.toml` to standard `0.20.32` and revision `b6ba9c21a65a6a5648ecf904b64c3b75295e136f`.
- [x] AC-03: Harmonize coordination workstream definitions in `.governance/manifest.json`.
- [x] AC-04: Pass local test suite and governance check with `GOV-PASS`.
