# Ticket 044: improve search retrieval with synonym expansion relaxed matching and cli limit

- **ID**: ticket-044
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Improve search retrieval and project discovery in `subactor_search`:
1. **Bilingual Synonym Expansion**:
   - Expand `SYNONYMS` with comprehensive developer/system vocabulary covering desktop/GUI, process control, terminal/console, reply/wait, keyboard/mouse automation, and tools.
2. **Conversational Polish & English Stop Words**:
   - Filter non-discriminating filler words (e.g., `znalezienia`, `wszystkich`, `umieją`, `które`, `celu`, `systemie`) so queries aren't falsely restricted by unindexed conversational words.
3. **Explicit OR & Query Relaxation Fallback**:
   - Support explicit `OR` clauses in query text.
   - Implement automatic query relaxation in `ask()`: when multi-term strict conjunction (`AND`) yields no matches, fall back to disjunctive (`OR`) scoring with BM25 ranking so relevant partial matches surface gracefully.
4. **CLI & HTTP `--limit` Control**:
   - Add `--limit` flag to `subactor-search ask` CLI and `/search` endpoint, validated in range 1..50.

## Acceptance criteria

- [x] AC-01: Expanded synonyms map Polish system and automation terms to English codebase equivalents.
- [x] AC-02: Stop words filter conversational Polish words from polluting FTS clauses.
- [x] AC-03: Explicit `OR` queries correctly disjoin expressions.
- [x] AC-04: Multi-term query relaxation returns high-scoring partial matches when strict AND is empty.
- [x] AC-05: `--limit` flag is supported on CLI and validated within 1..50.
- [x] AC-06: Test suite passes with 0 errors and governance check passes.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
