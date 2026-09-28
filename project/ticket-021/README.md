# ticket-021: Reuse document line offsets for intent evidence

- **ID**: ticket-021
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Workstream**: application
- **Created**: 2026-09-28

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: continue the measured Search performance roadmap (Planfile STARTER-021). The user requested tests, push and merge, and previously authorized independent Validator publication. Preserve the existing intent evidence response exactly.

Build one line index per source document rather than repeating splitlines(), newline counting and scanning for recurring descriptions in each record. Preserve Python splitlines boundaries, current LF-based line numbers, excerpt slices, Unicode, selectors, raw source hashes and malformed-input behavior. Add a paired synthetic benchmark. No new runtime dependencies, storage changes or service restart.

## Acceptance criteria

- [x] AC-01: Existing adapters emit byte-for-byte equivalent evidence objects for LF, CRLF and Unicode line boundaries, including repeated and absent needles.
- [x] AC-02: Intent tests and managed governance pass; paired 128/256/512-record benchmark keeps exact output parity and demonstrates document line splitting once per document.

## Validation

60 tests and 116 subtests pass, including the complete intent suite. Regression coverage compares the old evidence rule for every `splitlines()` separator, LF-based line numbering, CRLF, Unicode, absent and repeated descriptions, selectors, excerpt boundaries and source hashes. A 512-record document builds its line index once and reuses eight needle positions.

Seven paired benchmark rounds cover 128, 256 and 512 records with repeated and distinct descriptions. Every result digest matches. At 512 records, median time falls from 121.33 to 35.66 ms for repeated descriptions (3.40×) and from 117.98 to 41.64 ms for distinct descriptions (2.83×). At 256 records the measured range is 1.82–2.28×; 128-record reports are near parity (1.18–1.22×). Results are local synthetic measurements, not a production latency claim.

The per-document line index stores fixed-width offsets rather than one Python string per source line. At most 64 needle positions up to 256 characters are cached. Public evidence fields and the intent database schema are unchanged.
