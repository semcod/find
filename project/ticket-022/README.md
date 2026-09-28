# Ticket 022: Prototype Rust repository snapshot core

- **ID**: ticket-022
- **Owner**: agent:codex (user authorized execution)
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-09-28

## Goal and scope

Prototype an isolated Rust/PyO3 repository snapshot library under
`packages/search-snapshot-core/`. Measure the cost of Git metadata and file
candidate acquisition identified in the 2026-09-28 Search audit. Preserve
tracked and untracked files, Git ignore behavior, worktree provenance, symlink
exclusions, and explicit coverage errors. Compare the prototype with the
current Python path on fixtures and a bounded local repository sample.

The user explicitly asked to execute the next optimization and previously
authorized testing, push, and merge through protected local delivery. This
ticket does not authorize production integration or changes to a separately
owned repository.

## Acceptance criteria

- [x] AC-01: The Rust API returns a deterministic, bounded snapshot with HEAD,
  Git directory/common-directory provenance, tracked files, eligible
  untracked files, and explicit per-repository errors; tests cover Git and
  non-Git directories, ignored paths, symlinks, worktrees, and budgets.
- [x] AC-02: A reproducible paired benchmark compares exact output parity and
  acquisition time against the current Search Python path on fixtures and a
  bounded real local sample using equal four-worker limits; it reports exact
  parity on Search and Planfile Analyzer, 4.50x acquisition speedup there, and
  one incomplete-coverage repository excluded from the broader sample.
- [x] AC-03: The crate builds and its tests and Search governance checks pass;
  the prototype remains isolated from production indexing.

## Tracking boundary

This directory contains the bounded implementation intent. Optional
participant prose and raw command logs are not required delivery output.
