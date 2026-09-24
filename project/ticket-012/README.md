# ticket-012: Protected Docs managed-copy verification

- **ID**: ticket-012
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: complete the requested Search publication migration. OneDev ticket-456 installs published Docs 0.6 and derives managed-copy digests from the verified new-project package. Adopt that exact policy; preserve all managed source bytes. Authored repository ownership was corrected in PR11.

## Acceptance criteria

- [x] AC-01: Adoption matches the published Docs 0.6 revision and policy digest.
- [x] AC-02: Full product suite, governance and protected Docs with authenticated copy inventory pass.
- [ ] AC-03: Real PR verification through the deployed canonical OneDev profile and Validator publication.

Validation: all 34 tests and 7 subtests pass with managed governance. Published Docs 0.6 verifies the authored document and all three managed copies with zero findings or warnings. Full deployed PR flow remains the publication acceptance.
