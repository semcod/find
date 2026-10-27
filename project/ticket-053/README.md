# Ticket 053: Add ticket-orchestration intent capability and prioritize declared project descriptions

- **ID**: ticket-053
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-27

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: Authorized by the user to inspect, use, and repair `semcod/search` for finding autonomous ticket analysis and orchestration projects across `~/github/*/*`.

## Goal and scope

Improve `subactor_search` capability discovery and ranking for ticket/backlog analysis and orchestration, as well as declared project descriptions vs. analyzer function projections:
1. **`src/subactor_search/intent_query.py`**:
   - Add `ticket-orchestration` capability to `VOCABULARY` (matching PL/EN queries about ticket/task/backlog/planfile/sprint/campaign analysis, prioritization, DAG ranking, scheduling, and autonomous orchestration/execution) and bump `VERSION` to `intent-vocabulary/v7`.
2. **`src/subactor_search/intent_adapters.py` & `src/subactor_search/intent_index.py`**:
   - Raise declared README paragraph priority (`1 -> 4`), package description priority (`2 -> 4`), and SUMD paragraph priority (`3 -> 4`) so explicit project-level descriptions rank ahead of generic on-the-fly `code2schema.SchemaIR` function records (`priority=3`).
   - Bump `ADAPTER_VERSION` to `intent-adapters/v8` so incremental intent indexing refreshes existing records.
3. **`src/subactor_search/query.py`**:
   - Add Polish/English synonyms for orchestration (`orkiestracja`, `orkiestrowac`, `orchestration`, `orchestrator`), analysis (`analiza`, `analizowac`), backlog (`backlog`, `kolejka`), and tickets (`tickety`, `ticketow`, `zadania`, `zadan`) to `SYNONYMS`.
4. **`tests/test_intent.py` & `tests/test_search_improvements.py`**:
   - Add unit tests verifying `ticket-orchestration` NL/DSL compilation, declared README/pyproject description ranking ahead of `code2schema.SchemaIR` records, and Polish/English orchestration/ticket synonym expansion.

## Acceptance criteria

- [x] AC-01: `compile_intent` maps PL/EN ticket/backlog analysis and orchestration queries to `ticket-orchestration`.
- [x] AC-02: Declared project descriptions (`readme.declaration`, `package-description/v1`, `sumd.declaration`) use `priority=4` so they rank ahead of `code2schema.SchemaIR` function projections (`priority=3`).
- [x] AC-03: `query.py` `SYNONYMS` expands Polish/English ticket/backlog/orchestration/analysis terms for FTS5 retrieval.
- [x] AC-04: All unit and acceptance tests (`pytest` and `tests/intent_acceptance.py`) and `./project/governance-check.sh` pass with 0 errors.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
