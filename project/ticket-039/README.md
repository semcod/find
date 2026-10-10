# Ticket 039: pipeline gap diagnosis, bidirectional type matching, and dag critical path analysis

- **ID**: ticket-039
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: implement pipeline gap diagnosis, bidirectional type matching, and DAG critical path analysis.
- In `subactor_search.intent_search`:
  - Enhance `match_type` in `find_toolchains` to support bidirectional glob matching (`fnmatch(a, b) or fnmatch(b, a)`), allowing wildcard patterns in input/output queries.
  - Implement `diagnose_pipeline_gap(db_path, input_type, output_type, via=None, stage=None, max_effect=None) -> dict` under schema `subactor.pipeline/gap-diagnosis/v1`:
    - Identifies forward source boundary (`sources`, `source_produced_types`) and backward sink boundary (`sinks`, `sink_required_types`).
    - Computes missing intermediate bridges (`missing_bridges`) and suggested adaptations (`suggested_adaptations`).
    - Produces a clear diagnostic explanation when no toolchain can be formed.
  - Implement `format_gap_toon(gap_report: dict) -> str` for compact LLM-friendly serialization.
  - In `search_intents`: automatically attach `gap_diagnosis` when a requested `chain:` query finds 0 toolchains.
  - In `simulate_pipeline_execution`:
    - Compute `max_concurrency` (peak parallel steps in any batch).
    - Compute `critical_path` (sequence of step IDs determining DAG critical path).
    - Compute `critical_path_length` and include in `subactor.pipeline/simulation/v1`.
- In `subactor_search.__main__`:
  - Add CLI command `diagnose-gap` with `--input/-i` and `--output/-o` arguments.
  - Add `--diagnose` flag to `subactor-search toolchain`.
  - Add HTTP route `GET /pipeline/diagnose`.
- In `subactor_search.mcp_server`:
  - Expose `diagnose_pipeline_gap` in MCP tools and dispatch handler.
- In `tests/`:
  - Add unit, integration, CLI, HTTP, and MCP tests in `tests/test_intent.py`.
  - Update `tests/test_mcp.py` tool listing assertion.

## Acceptance criteria

- [x] AC-01: Bidirectional type matching in `find_toolchains` matches wildcard queries in both directions.
- [x] AC-02: `diagnose_pipeline_gap` produces structured gap analysis under `subactor.pipeline/gap-diagnosis/v1`.
- [x] AC-03: `simulate_pipeline_execution` computes `max_concurrency`, `critical_path`, and `critical_path_length`.
- [x] AC-04: Full CLI (`diagnose-gap`, `--diagnose`), HTTP (`/pipeline/diagnose`), and MCP (`diagnose_pipeline_gap`) parity.
- [x] AC-05: 100% test pass rate across pytest suite and `./project/governance-check.sh` reports 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.

