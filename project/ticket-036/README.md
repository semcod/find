# Ticket 036: add toolchain constraint filters mermaid visualization and plan export

- **ID**: ticket-036
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: add constraint filters, Mermaid visualization, and pipeline execution plan export to toolchain composition search.
- In `subactor_search.intent_search`:
  - Enhance `find_toolchains` with optional constraints:
    - `via`: filter toolchains requiring at least one step matching capability, project, or domain glob pattern (e.g. `via="dsl-*"`, `via="*diff*"`).
    - `stage`: filter toolchains requiring at least one step in the specified stage (e.g. `stage="validate"`).
    - `max_effect`: filter out steps exceeding the allowed effect level (`pure` < `read` < `write` < `controlled-effects` < `system-effects`).
  - Add Mermaid diagram serializer `format_toolchain_mermaid(result: dict) -> str` emitting clean `flowchart LR` graphs with labeled intermediate data edges and stage badges.
  - Add structured pipeline execution plan generator `format_pipeline_plan(result: dict, index: int = 0) -> dict` declaring steps, dependencies, inputs, outputs, and execution prerequisites under schema `subactor.pipeline/plan/v1`.
- In `subactor_search.__main__`:
  - Support `--via`, `--stage`, `--max-effect`, `--mermaid`, and `--plan` in CLI `subactor-search toolchain`.
  - Support `via`, `stage`, `max_effect`, and `format=mermaid|plan` in HTTP route `GET /toolchain`.
- In `subactor_search.mcp_server`:
  - Expose `via`, `stage`, `max_effect`, and `format` (`"json"`, `"toon"`, `"mermaid"`, `"plan"`) in the `find_toolchain` tool.
- In `tests/`:
  - Add tests in `tests/test_intent.py` verifying `--via`, `--stage`, `--max-effect`, Mermaid formatting, plan export, and CLI/HTTP/MCP parity.

## Acceptance criteria

- [x] AC-01: `find_toolchains` filters paths matching `via`, `stage`, and `max_effect` constraints.
- [x] AC-02: `format_toolchain_mermaid` outputs syntactically valid `flowchart LR` Mermaid graphs.
- [x] AC-03: `format_pipeline_plan` exports structured execution plan under `subactor.pipeline/plan/v1`.
- [x] AC-04: Full CLI, HTTP, and MCP interface parity for constraints, Mermaid, and plan exports.
- [x] AC-05: 100% test pass rate and `./project/governance-check.sh` passes with 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.
