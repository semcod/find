# ticket-011: Canonical Search documentation

- **ID**: ticket-011
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: complete the requested Search publication migration. An authenticated OneDev replay found DOCS_OWNER because the acceptance document still names subactor/search. Correct canonical ownership and document the already merged discovery behavior.

## Acceptance criteria

- [x] AC-01: Search authored documentation names semcod/search and the current discovery behavior.
- [x] AC-02: Product suite and governance pass; protected Docs validates the authored document.
- [ ] AC-03: Publish and merge the bounded prerequisite; the separate managed-copy adoption remains explicit.

Validation: 34 product tests and 7 subtests pass with the managed governance gate. The authored acceptance document has no Docs findings. Four pre-existing findings on the verified SNAPSHOT_MIGRATION standard copy remain for the dependent Docs 0.6 adoption; the canonical OneDev profile is not activated before that full canary passes.
