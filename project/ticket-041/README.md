# Ticket 041: Intent search: hybrid candidate retrieval and optional LLM reranking

- **ID**: ticket-041
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Implement hybrid candidate retrieval and optional bounded LLM reranking in `search_intents` (STARTER-029):
1. **Hybrid Candidate Retrieval & Union Scoring**:
   - Enforce hard constraints (scope/project/org, domain, stage, I/O types, and effects) deterministically.
   - Pool and union candidate records across lexical token matches, declared capability matches, and structural operation contracts.
   - Assign candidate sources (`candidate_sources`: `["capability", "lexical", "structural"]`) and composite hybrid scoring.
2. **Optional Bounded LLM Reranking**:
   - Optional rerank mode (`--rerank` flag in CLI, `rerank:true` in DSL, `rerank` parameter in HTTP and MCP).
   - Pluggable `rerank_fn` with schema validation of model output (validates scores in 0.0..1.0 and explanation reasons).
   - In-memory deterministic LRU/digest cache by query hash, candidate set, and model identifier to eliminate redundant LLM calls.
   - Deterministic offline fallback: when LLM is unavailable, unconfigured, or returns invalid schemas, safely fall back to hybrid deterministic ranking with clear status reporting (`fallback_offline`, `fallback_validation_error`, `executed`, `cached`).
   - Hard invariant: LLM score never proves semantic equivalence or bypasses strict filters.
3. **Retrieval Benchmark & Metrics**:
   - Provide `benchmark_intent_retrieval` to evaluate ranking quality: precision@5, recall@5, MRR, latency (p50/p95), and cost accounting.
4. **CLI, HTTP, MCP & TOON Parity**:
   - CLI: `subactor-search intent --rerank ...`
   - HTTP: `GET /intent?q=...&rerank=true`
   - MCP: `search_intents` tool parameter `"rerank": {"type": "boolean"}`
   - TOON: output `RANK: score=... reason=...` when reranking is active.

## Acceptance criteria

- [x] AC-01: Deterministic hybrid candidate retrieval unions capability, structural, and lexical matches under strict constraint enforcement.
- [x] AC-02: Bounded LLM reranker validates model JSON output, caches scores by hash, and falls back to deterministic hybrid order offline.
- [x] AC-03: `benchmark_intent_retrieval` calculates precision@5, recall@5, MRR, and p50/p95 latency metrics.
- [x] AC-04: Full parity across CLI (`--rerank`), HTTP (`/intent?rerank=true`), and MCP (`search_intents` with `rerank` parameter) with TOON support.
- [x] AC-05: All tests pass with 0 errors and 0 governance warnings.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

## Validation

Run pytest on `tests/test_intent_matching.py` and `tests/test_intent_hybrid_rerank.py`. Verify governance checks via `./project/governance-check.sh`.
