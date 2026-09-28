# ticket-019: Bounded organization FTS scope

- **ID**: ticket-019
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Workstream**: application
- **Created**: 2026-09-28

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: the user asked to continue the Search performance audit and optimization. Deliver the measured SQL improvement before pursuing Rust extraction. Audit evidence: artifact:search-performance-audit/20260928 (external local report).

Restrict project-phrase FTS prefilters to tiny scopes, retaining SQL identity filters and original-expression BM25 ranking. Add regression coverage and a reproducible, read-only comparison benchmark. The user explicitly requested push and merge on 2026-09-28. Publish through local OneDev and independent Validator; production deployment and Rust migration remain separate follow-ups.

## Acceptance criteria

- [x] AC-01: Broad organization, wildcard, language and project scopes preserve evidence, ranking, tie order, citations and empty results, including tokenization collisions and task overrides.
- [x] AC-02: Full product/diagnostic tests and governance pass in the dedicated checkout. A paired fleet benchmark records baseline/candidate timing and exact evidence parity without changing the production index.

## Remaining audit roadmap

Avoid redacting and parsing unchanged files before fingerprint comparison; prototype a reusable Rust repository snapshot core, then evaluate a shared evidence-text core. Preserve uncommitted source detection and explicit coverage. This ticket does not claim these follow-ups implemented.

## Validation

49 tests and 103 subtests passed, including diagnostic HTTP coverage and a new 130-project ranking/citation oracle. Managed governance passes with zero findings; whitespace check passes. The same oracle passed against the baseline before implementation.

Paired benchmark: 933 projects / 115927 chunks, five measured rounds plus warmup per version/query, alternating execution order on one private SQLite backup. All seven queries preserve the exact evidence digest. Host load was approximately 33; these are local medians, not a production SLA.

| Query | Baseline ms | Candidate ms | Ratio |
| --- | ---: | ---: | ---: |
| org:semcod topic:tests limit:5 | 3319.11 | 496.42 | 6.69 |
| org:subactor topic:install limit:5 | 2403.49 | 137.77 | 17.45 |
| org:autogrammar text:python limit:5 | 256.85 | 106.39 | 2.41 |
| project:semcod/search topic:tests limit:5 | 329.99 | 322.78 | 1.02 |
| org:semcod lang:Python topic:tests limit:5 | 3201.04 | 594.36 | 5.39 |
| project:semcod/* topic:tasks limit:5 | 2368.63 | 269.86 | 8.78 |
| text:sqlite limit:5 | 16.39 | 16.29 | 1.01 |

Reproduce with the material benchmark script (reads the input database, writes only a disposable private backup):

```sh
PYTHONPATH=src python3 tests/benchmark_scope.py --db "$SEARCH_BENCHMARK_DB" --baseline-ref 6863bd41d9b71fbbcaa2a6ee3627798616306125 --rounds 5
```

Raw benchmark and managed continuity evidence are external under artifact:search019.performance. Publication is authorized and pending the independent exact-head gates; deployment remains outside this slice. Source remains compatible with the existing index.
