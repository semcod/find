# Ticket 038: unify chain query dsl and add pipeline execution dag simulation

- **ID**: ticket-038
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: unify toolchain composition queries into intent DSL/NL compiler and add pipeline execution DAG simulation.
- In `subactor_search.intent_query`:
  - Add `chain` and `toolchain` to `QUERY_FIELDS` and `IntentQuery`.
  - Support DSL syntax `chain:input->output` or `toolchain:input->output`.
  - Support natural language extraction of toolchain composition queries (e.g. `znajdź łańcuch od input do output`, `find pipeline from input to output`).
- In `subactor_search.intent_search`:
  - Enhance `search_intents`: when `query.chain` is set, execute `find_toolchains` and embed the resulting toolchains, plan, and Mermaid diagram into the search result.
  - Implement `simulate_pipeline_execution(plan: dict) -> dict` under schema `subactor.pipeline/simulation/v1`:
    - First validates plan with `validate_pipeline_plan`.
    - Resolves topological DAG execution order and calculates parallel execution batches (`batches`), identifying steps capable of running concurrently.
    - Traces artifact data flow stage-by-stage and verifies that all inputs are satisfied.
    - Computes execution metrics: `step_count`, `batch_count`, `concurrency_factor`, `stages`, and `peak_effect`.
- In `subactor_search.__main__`:
  - Add CLI `simulate-plan` command accepting plan JSON from file or stdin.
  - Add `--simulate` flag to `subactor-search toolchain`.
  - Add HTTP route `/pipeline/simulate` (supporting GET and POST).
- In `subactor_search.mcp_server`:
  - Expose `simulate_pipeline_execution` in MCP tools and dispatch handlers.
- In `tests/`:
  - Add tests in `tests/test_intent.py` verifying DSL/NL chain compilation, `search_intents` chain embedding, DAG parallel batches simulation, and CLI/HTTP/MCP interfaces.

## Acceptance criteria

- [x] AC-01: Intent DSL and NL compiler parse `chain:input->output` and populate `query.chain`.
- [x] AC-02: `search_intents` embeds toolchain composition results when `chain` is requested.
- [x] AC-03: `simulate_pipeline_execution` resolves parallel execution batches, artifact flow, and metrics under `subactor.pipeline/simulation/v1`.
- [x] AC-04: Full CLI (`simulate-plan`, `--simulate`), HTTP (`/pipeline/simulate`), and MCP (`simulate_pipeline_execution`) parity.
- [x] AC-05: 100% test pass rate across pytest suite and `./project/governance-check.sh` reports 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.
