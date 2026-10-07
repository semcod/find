# Ticket 029: Expand governance manifest schema support in profile extraction and intent adapter

- **ID**: ticket-029
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-07

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: expand governance manifest recognition in indexer profile extraction and intent adapters to accept real-world wellmanifest schemas (`new-project.governance/v2`, `wellmanifest.manifest/v1`, and `new-project.manifest/v1`).
- Tag `standards` with `new-project` whenever `.governance/manifest.json` is present or schema matches `new-project*` or `wellmanifest*`.
- Extract description and project metadata from both `new-project.manifest/v1` and `new-project.governance/v2` formats.
- Retain high-precision safe file allowlisting.

## Acceptance criteria

- [x] AC-01: Profile extractor correctly recognizes `new-project.governance/v2` and adds `new-project` to standards.
- [x] AC-02: Intent adapter handles all manifest schema variants without failing or returning unhandled gaps.
- [x] AC-03: All tests pass and governance check passes.

## Tracking boundary

Scoped strictly to `src/subactor_search/` and `tests/`.
