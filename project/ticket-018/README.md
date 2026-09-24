# Ticket 018: Task topic explicit kind regression

- **ID**: ticket-018
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION

SESSION_EXECUTION_AUTHORIZATION: continue repairs and merging; fixes final acceptance regression introduced by PR23. Planfile carries the matching defect.

## Acceptance criteria

- [x] AC-01: task topic with explicit docs/code kind finds matching non-ticket documents; default task kind retains the existing source restriction.
- [ ] AC-02: Full tests and governance pass, protected publication and pinned deployment verify the reproduction.

Validation: 48 tests and 49 subtests pass with managed governance. Source publication and the deployed HTTP reproduction are tracked through protected receipts.
