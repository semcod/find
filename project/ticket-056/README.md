# Ticket 056: Liquid D1 System One decision reranker and AST projection bridge

- **ID**: ticket-056
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-11-02

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: User-authorized ecosystem improvement to integrate the fast local Liquid D1 SLM (`d1:3b` / LFM 2.5) for typed multiple-choice decisions (JEV / System One) and bridge AST projections (`code2llm` / `code2logic`) in `semcod/search`.

## Goal and scope

1. **`src/subactor_search/decision_adapter.py`**:
   - Provide a lightweight, modular decision adapter leveraging `subllm.decisions.decide` with model `d1:3b` (and other System One models).
   - Format candidate pools into structured choice criteria: candidate ID -> concise description, project, operation URI, and capabilities.
   - Query local Ollama `/v1/systemone` endpoint with bounded keep-alive and configurable socket timeout.
   - Normalize output probability distributions to match `validate_rerank_output` requirements (`0.0 <= score <= 1.0`, reason `<= 300` chars).
   - Graceful fallback: when the local decision endpoint or `subllm` is unreachable, raise or signal cleanly so `rerank_candidates` falls back to `hybrid_score`.

2. **`src/subactor_search/intent_search.py`**:
   - Connect `d1_reranker` as an optional or default reranking function when reranking is requested (`--rerank` flag) and no custom function is supplied.
   - Preserve offline resilience: if `d1:3b` is not installed or offline, seamlessly fall back to hybrid deterministic scoring (`status: fallback_offline`).

3. **`src/subactor_search/intent_code.py`**:
   - Support indexing and resolving code functions and symbols from AST projections (`code2llm` `map.toon.yaml` / `projections.json` and `code2logic` `function.toon`).
   - Project candidate metadata suitable for multiple-choice decision evaluation.

4. **`src/subactor_search/__main__.py`**:
   - Expose `--model` / `--reranker` options for CLI `ask` command, defaulting to `d1:3b` when `--rerank` is supplied.

5. **`tests/test_decision_adapter.py`**:
   - Test choice question construction and candidate payload mapping.
   - Test response validation, score bounding, and ranking output format.
   - Test offline fallback when inference times out or errors.
   - Test real `d1:3b` execution when the local daemon is running.
   - Verify line length limit ($\le 500$ lines) across all modified and newly created modules.

## Acceptance criteria

- [x] AC-01: `d1_reranker` properly builds typed choice questions for candidate pools and returns valid candidate scores and explanations.
- [x] AC-02: `rerank_candidates` uses `d1_reranker` when requested, falling back to hybrid ranking if the local model is offline.
- [x] AC-03: AST symbols from `code2llm` (`map.toon.yaml`) and `code2logic` (`function.toon`) can be extracted and formatted for decision matching.
- [x] AC-04: CLI `ask --rerank` activates the decision adapter.
- [x] AC-05: All modified and created Python files do not exceed 500 lines, `project/governance-check.sh` passes with 0 errors and 0 warnings, and test suite passes.
