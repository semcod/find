# Ticket 044: improve search retrieval with synonym expansion relaxed matching and cli limit

- **ID**: ticket-044
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Improve search retrieval and project discovery in `subactor_search`:
1. **Bilingual Synonym Expansion**:
   - Expand `SYNONYMS` with comprehensive developer/system vocabulary covering desktop/GUI, process control, terminal/console, reply/wait, keyboard/mouse automation, and ecosystem tools.
2. **Conversational Polish & English Stop Words & Topic Protection**:
   - Filter non-discriminating filler words (e.g., `znalezienia`, `wszystkich`, `umieją`, `które`, `celu`, `systemie`) so queries aren't falsely restricted by unindexed conversational words.
   - Prevent conversational phrases (e.g. `do wykonania zadania`, `w celu napisania`) from falsely triggering `topic:tasks` (forcing `kind:task`) or `topic:stack`.
   - Expand `GENERIC_ALIASES` to include `shell`, `terminal`, `agent`, `session`, `desktop`, `pc`, `driver`, `client` so generic domain keywords never hijack queries as single-project filters (such as `subactor/shell`).
3. **Explicit OR & Query Relaxation Fallback**:
   - Support explicit `OR` clauses in query text.
   - Implement automatic query relaxation in `ask()`: when multi-term strict conjunction (`AND`) yields no matches, fall back to disjunctive (`OR`) scoring with BM25 ranking so relevant partial matches surface gracefully.
4. **On-the-Fly Code Intent Extraction via `autogrammar/code2schema` & AST**:
   - Create `intent_code.py` providing fast, bounded AST and `code2schema` extraction of CQRS roles, docstrings, and function side-effects.
   - Dynamically extract and index code intents on the fly when static schemas are absent, enabling immediate retrieval of projects like `autogrammar/tillm` and `semcod/terminal-reply-agent`.
   - Add new first-class capabilities to `VOCABULARY`: `terminal-control`, `desktop-gui-control`, `env-map-generation`.
   - Add `subactor-search extract-intent <path>` CLI command.
   - Implement hybrid intent bridging in `ask()` to surface projects providing detected capabilities.
5. **CLI & HTTP `--limit` Control**:
   - Add `--limit` flag to `subactor-search ask` CLI and `/search` endpoint, validated in range 1..50.

## Acceptance criteria

- [x] AC-01: Expanded synonyms map Polish system and automation terms to English codebase equivalents.
- [x] AC-02: Stop words filter conversational Polish words from polluting FTS clauses.
- [x] AC-03: Explicit `OR` queries correctly disjoin expressions.
- [x] AC-04: Multi-term query relaxation returns high-scoring partial matches when strict AND is empty.
- [x] AC-05: `--limit` flag is supported on CLI and validated within 1..50.
- [x] AC-06: `GENERIC_ALIASES` prevents generic terms (`shell`, `terminal`) from hijacking repository scope.
- [x] AC-07: On-the-fly code intent extraction via `code2schema` and AST generates valid CQRS records and maps `terminal-control` / `desktop-gui-control`.
- [x] AC-08: `autogrammar/tillm` is retrieved for terminal LLM agent driving and automation queries.
- [x] AC-09: Test suite passes with 100% success (159 passed) and governance check passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
