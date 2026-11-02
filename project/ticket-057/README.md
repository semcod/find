# Ticket 057: Resilient loopback systemone fallback and subllm path resolution

- **ID**: ticket-057
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-11-02

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: User-authorized ecosystem improvement to resolve runtime environment isolation and ensure zero-dependency loopback fallback for `/v1/systemone` in `decision_adapter.py`.

## Goal and scope

1. **`src/subactor_search/decision_adapter.py`**:
   - Add auto-discovery for `subactor/subllm` from candidate workspace paths (`$HOME/github/subactor/subllm/src`, `Path(__file__).parents...`) so environments without active subllm wheel installations can transparently load the SDK.
   - Implement a direct, zero-dependency loopback HTTP POST fallback to `http://127.0.0.1:11434/v1/systemone` using standard library `urllib.request` when `subllm` is not importable.
   - Graceful fallback: when Ollama is offline or returns error, return empty rankings or let `validate_rerank_output` / `rerank_candidates` degrade to deterministic hybrid scoring.

2. **`src/subactor_search/__main__.py`**:
   - Ensure `logger` is properly initialized with `logging.getLogger(__name__)`.
   - Ensure exceptions in CLI rerank do not crash `subactor-search`.

3. **`tests/test_decision_adapter.py`**:
   - Test loopback fallback path when `subllm` is not in sys.modules.
   - Test CLI `subactor-search extract-intent` does not fail when `subllm` is mocked or absent.
   - Ensure all files remain $\le 500$ lines.

## Acceptance criteria

- [x] AC-01: `decision_adapter.py` discovers `subllm` via candidate paths and provides native loopback fallback.
- [x] AC-02: `__main__.py` has `logger` defined and handles reranking exceptions gracefully without crash.
- [x] AC-03: `tests/test_decision_adapter.py` verifies both paths and passes all 9+ tests.
- [x] AC-04: Line counts $\le 500$, `governance-check.sh` passes 0 errors 0 warnings, full test suite passes.
