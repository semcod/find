# Ticket 024: Validated intent query URI and Polish paraphrases

- **ID**: ticket-024
- **Owner**: codex / user-authorized continuation
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-10-03

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: user requested continuation, implementation, improvement and merge on 2026-10-03. Implements bounded portions of Planfile STARTER-026 and STARTER-030 (GitHub #35 and #39). Adopt the exact, validated URI boundary of wellmanifest/nl-uri-dsl-llm@0b9f0f11647607b711ad248b978c13f95dbd33e2 for read-only intent queries. Preserve existing DSL and controlled NL behavior; do not claim semantic-v1 model quality or execute operations.

## Acceptance criteria

- [x] AC-01: Polish translation/conversion paraphrases resolve to the same capability DSL as English; unsupported meanings and constraints remain explicit failures.
- [x] AC-02: Only search://intent/query is accepted; URI round-trip is canonical and rejects unknown operations, duplicate/unknown fields, malformed percent encodings, credentials, fragments and invalid arguments.
- [x] AC-03: Declared-only I/O mode excludes vocabulary-inferred matches while preserving compatible default retrieval and citations.
- [x] AC-04: Regression tests, complete Python tests and managed governance checks pass; protected publication remains pending and must bind the exact head.

## Tracking boundary

This ticket owns only the three declared source/test paths. Broader IR, semantic ranking and analyzer integration remain linked backlog work.

## Verification

Regression-first baseline: five subcase errors and one conversion-direction failure reproduced. Final complete suite: 77 passed, 1 optional Rust test skipped, 138 subtests passed. Managed gate: 0 errors and 0 warnings. URI inputs use the same validator across CLI, HTTP and MCP. No operations are executed. Broader semantic ranking, producer I/O exports and measured paraphrase quality remain backlog work.
