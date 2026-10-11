# Ticket 040: Expose declared versus inferred I-O matching and coverage in intent search

- **ID**: ticket-040
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Expose declared versus inferred I/O matching details and coverage in `search_intents` (STARTER-030 follow-up):
1. **Per-record Match Explanation (`match_explanation`)**:
   - Provide a dedicated explanation object for every returned hit:
     - `matched_capabilities`: Capabilities from the query satisfied by this record.
     - `io`: Exact matching details for `input`, `output`, and `effect` (recording `mode`: `"declared"`, `"inferred"`, or `null`, matched values, and `is_strictly_declared` vs `is_inferred`).
     - `lexical_terms`: Exact matched query text tokens.
     - `domain`: Matched domain constraint.
     - `stage`: Matched pipeline stage constraint.
     - `source_hash`: Source readback SHA256 of the cited evidence and contract digest.
     - `summary`: Concise, human- and LLM-friendly explanation string (e.g. `Matched capabilities ['nl-to-dsl'] with declared output 'dsl' and inferred input 'natural-language'`).
2. **Query Coverage and Staleness (`coverage` metadata)**:
   - Surface top-level query coverage in `retrieval` / `coverage`:
     - `total_hits`: Count of returned results.
     - `declared_io_hits`: Count of results satisfying constraints strictly via declared contracts.
     - `inferred_io_hits`: Count of results matching via vocabulary inference.
     - `head_matched_hits`: Results with verified matching head commit.
     - `staleness_detected`: Boolean flag indicating if any record's index snapshot diverges from current repository head.
     - `runtime_verified`: Explicitly false (reflecting static capability projections).
3. **Strict Declared-Only I/O Mode & Query Support**:
   - Explicit `io:declared` constraint in query DSL and `--io` flag in CLI (`subactor-search intent`), HTTP API (`/intent?io=declared`), and MCP tool (`search_intents` parameter `io`).
   - In TOON formatting (`format_toon`), output `IO:` and `M:` summary lines for compact LLM inspection.
4. **Negative Examples & Test Suite**:
   - Regression and contract tests verifying strict rejection of inferred-only records under `io:declared`, correct attribution of `declared` vs `inferred` in `match_explanation`, TOON formatting, and CLI/MCP parity.

## Acceptance criteria

- [x] AC-01: Every result in `search_intents` contains an accurate `match_explanation` detailing `matched_capabilities`, `io` matching modes (`declared` vs `inferred`), `source_hash`, and a human-readable `summary`.
- [x] AC-02: Root intent response exposes `coverage` metrics distinguishing `declared_io_hits`, `inferred_io_hits`, and staleness indicators.
- [x] AC-03: `format_toon` serializes match explanations and I/O status cleanly for LLM token efficiency.
- [x] AC-04: CLI `subactor-search intent --io declared`, HTTP endpoint `/intent?io=declared`, and MCP tool `search_intents` with `io` parameter enforce declared-only filtering with full parity.
- [x] AC-05: All tests pass with 0 errors and 0 governance warnings.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

## Validation

Run pytest on `tests/test_intent.py` and `tests/test_intent_matching.py`. Verify governance checks via `./project/governance-check.sh`.
