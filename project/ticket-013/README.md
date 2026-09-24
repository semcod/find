# Ticket 013: Evidence-backed intent search

- **ID**: ticket-013
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-09-24

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: user requested implementation of intent search using existing repositories, dependency efficiency, local Planfile defect recording, GitHub Issues sync verification and three examples. Extend semcod/search because it already owns storage, discovery, citations, CLI, HTTP and MCP. Consume wellmanifest DSL, Intract, code2schema and Reflex projections. Publication is a separate delivery state.

## Acceptance criteria

- [x] AC-01: Typed intent retrieval matches capabilities beyond literal query words, with evidence, explicit unsupported constraints and validated filters.
- [x] AC-02: Reuse bounded acquisition and independent ecosystem contracts, with incremental refresh, provenance and no runtime dependency on target code.
- [x] AC-03: Existing and new tests, full governance and CLI/HTTP/MCP parity pass.
- [x] AC-04: Demonstrate three searches against real repositories and verify returned citation hashes.
- [x] AC-05: Record observed defects in local Planfile and verify selective GitHub Issues round-trip plus idempotence.

Validation: 44 tests and 20 subtests; three real-fleet examples with verified source SHA-256, 234 repositories. Planfile STARTER-009..013 map to GitHub issues 13..17; replay creates no duplicates, inbound updates the same five, and STARTER-012 done propagates to closed issue 16. Canonical acceptance documentation is queued as ticket-014 in docs/analysis/acceptance.md.
