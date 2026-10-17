# Ticket 051: Fix serve port arg, FTS5 double-MATCH CTE latency, NL query hijacking, and intent symbol search

- **ID**: ticket-051
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-10-16

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: Authorized via autonomous health remediation request for `semcod/search`.

## Goal and scope

Fix runtime defects and performance bottlenecks in `subactor_search`:
1. **`src/subactor_search/__main__.py`**:
   - Add `--port` argument (default `8766`) to the `serve` subcommand parser so `subactor-search serve` does not crash with `AttributeError: 'Namespace' object has no attribute 'port'`.
2. **`src/subactor_search/indexer.py`**:
   - Add archive/worktree/generated artifact directory names (`"preserved-worktrees"`, `"koru-worktrees"`, `"koru-audits"`, `"code2llm_output"`, `"docs-generated"`, `"comparison_output"`, `"2025"`, `"2026"`) to `SKIP` so `discover()` does not index non-repo worktree/archive folders as projects.
   - Prioritize `src/` source files ahead of `tests/` and `examples/` within code priority in `acquire()` so `max_files` truncation does not starve `src/` implementation modules.
3. **`src/subactor_search/query.py`**:
   - Expand `GENERIC_ALIASES` with common English technical words that collide with repository names.
   - In `parse_nl()`, prevent multi-word NL queries containing multiple unprefixed short repo aliases from crashing with `ValueError("Niejednoznaczny projekt")` when more than 1 non-project word exists, while preserving ambiguity detection for explicit project references.
   - In `parse_nl()` topic matching, avoid matching `startswith("run")` against `"runtime"` or matching topic prefixes on `snake_case` code identifiers containing `_`.
4. **`src/subactor_search/search.py`**:
   - Replace the slow double-`MATCH` `WITH scores AS MATERIALIZED (...)` CTE in `ranked` with a single-pass `search_fts` query computing `bm25(search_fts, 1, 2, 2) AS score` directly.
   - In `format_toon`, read `sha = ev.get("sha256") or ev.get("file_sha256", "")` so TOON output emits non-empty `H:` hashes.
5. **`src/subactor_search/intent_adapters.py` & `src/subactor_search/intent_search.py`**:
   - Add `"none": 0` to `EFFECT_LEVELS` so functions with `"side_effects": ["none"]` are classified as `effect_level = 0` (`pure`).
   - Include `target.get("symbol")` and `target.get("reported_file")` in `lexical_match()` and fallback identity keys so `code2schema` function symbols are searchable even when docstrings exist and are not collapsed to 1 per project when `operation_uri == ""`.
6. **Tests (`tests/test_search_improvements.py`)**:
   - Add regression tests covering `serve --port`, `format_toon` `H:` hash output, `parse_nl` not hijacking `"quality gate"` or `"runtime error"`, and `EFFECT_LEVELS["none"] == 0`.

## Acceptance criteria

- [x] AC-01: `subactor-search serve` accepts `--port` (default 8766) without `AttributeError`.
- [x] AC-02: `indexer.py` skips archive/worktree/generated directories and prioritizes `src/` files in `acquire()`.
- [x] AC-03: `query.py` `parse_nl()` does not hijack common technical terms (`quality gate`, `runtime error`, `snake_case` identifiers) or crash on multi-word queries with multiple generic repo words.
- [x] AC-04: `search.py` executes single-pass FTS5 `bm25(...)` ranking and `format_toon` outputs `H: <sha256>`.
- [x] AC-05: `intent_search.py` and `intent_adapters.py` map `"none"` side effects to `0` and index/match `symbol` and `reported_file`.
- [x] AC-06: All existing and new tests in `tests/` pass and `./project/governance-check.sh` passes.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
