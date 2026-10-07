# Ticket 028: Support wellmanifest usermanual and governance manifest in search indexer

- **ID**: ticket-028
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-07

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: user requested inspecting all repos across ~/github/*/* via search and improving search to recognize and index wellmanifest standards (docs, logs, reuse, usermanual, merge, worktrees) so that the purpose and capabilities of each project are easily discovered and understood.

Deliver bounded indexer and intent adapter support for `wellmanifest.usermanual/v1` and `new-project.manifest/v1`:
- Allowlist `docs/usermanual.yaml`, `usermanual.yaml`, `USER_MANUAL.md`, `docs/USER_MANUAL.md`, `.governance/manifest.json`, and `.governance/package-manifest.json` in acquisition report paths.
- Extract `summary`, `usermanual`, `description`, and `standards` in `extract_profile`.
- Index declared capabilities and queries/commands from `wellmanifest.usermanual/v1` in `intent_adapters.py`.
- Index declared project purpose and standard adoptions from `new-project.manifest/v1` in `intent_adapters.py`.

## Acceptance criteria

- [x] AC-01: Indexer safely acquires usermanual and governance manifest artifacts and records standards in project profiles.
- [x] AC-02: Intent adapter projects wellmanifest usermanual summaries, queries, and commands into searchable intent records with exact evidence.
- [x] AC-03: Regression tests pass (100% pass) and governance check exits 0.

## Tracking boundary

All changes stay within `src/subactor_search/` and `tests/`. No runtime execution of target projects.
