# ticket-020: Skip unchanged project projection work

- **ID**: ticket-020
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Workstream**: application
- **Created**: 2026-09-28

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: continue the measured Search optimization roadmap, Planfile STARTER-020. The user previously authorized push and merge; publish through local OneDev and the independent Validator. No production reindex, service restart, new dependency or Rust repository in this slice.

Move raw-content fingerprint comparison ahead of redaction and profile parsing. Continue reading and hashing selected bytes, observing coverage, languages and HEAD. Changed projects retain atomic complete projection replacement; document-level reuse is a separate possible follow-up.

## Acceptance criteria

- [x] AC-01: Warm unchanged refresh skips projection work while uncommitted edits, selection changes, languages, limits, redaction and error recovery remain equivalent to fresh indexing.
- [x] AC-02: Product tests, diagnostics and managed governance pass; paired private-index benchmark reports timings, projection counts and exact stable output parity.

## Validation and compatibility

57 tests and 107 subtests pass, including 8 incremental tests. The two new shortcut assertions failed on the baseline and pass with the change. Checks cover same-size/same-mtime uncommitted edits, candidate languages beyond the document budget, byte/file limits, task state transitions, redaction, invalid UTF-8, binary content, symlink replacement, root collisions, version invalidation and recovery after an acquisition failure. Fresh-index rows and ordered citation evidence match.

Paired synthetic benchmark: 20 projects, 820 files, five alternating rounds per phase, separate temporary indexes and four workers. Unchanged median: 1171.96 ms to 173.57 ms (6.75x); one-file change: 1159.89 ms to 239.15 ms (4.85x). Unchanged projection calls drop from 820 redactions / 20 profiles to zero; one-file changes perform 41 / 1 instead of 820 / 20. All paired stable projection/citation digests and FTS integrity checks pass. These synthetic figures are not a production SLA. The benchmark also supports read-only source fleets with disposable indexes.

The versioned input fingerprint changes from indexer/v3 to indexer/v4: the first subsequent refresh rebuilds each selected project once. The SQLite schema and read API remain compatible. Future projection changes must bump the indexer version. Raw text exists only transiently in acquisition; all persisted documents still pass redaction. Changed projects still rebuild all their documents atomically.

Reproduce: `PYTHONPATH=src python3 tests/benchmark_refresh.py --baseline-ref 9c4847e5013a242e4e050f1222580f6cb3c9de9d --rounds 5`.

Publication uses local OneDev and the protected independent Validator. No service restart or production index mutation is included.
