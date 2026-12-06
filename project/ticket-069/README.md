# Ticket 069: Improve fleet discovery, credential-code redaction, git-forge-sync intent, project grouping and similarity search

- **ID**: ticket-069
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-06

## Goal and scope

Resolve the five diagnosed retrieval and discovery defects in `subactor_search` (`semcod/search`):
1. Remove `.nlp2dsl/registry/environment.doql.less` from `REPORT_PATHS` in `indexer.py` to stop host-container BM25 poisoning while retaining `.nlp2dsl/registry/environment.json` and `.yaml`.
2. Record symlink organization/repository aliases (`discover_aliases`) and sanitized `git remote origin` (`git_remote_origin`) into `profile` and fingerprint without creating duplicate `projects` rows; match aliases in `projects()` and `ask()`.
3. Add the `git-forge-sync` capability to `intent_query.py` (`intent-vocabulary/v8`) and auto-refresh intent projections during `index` (with `--skip-intents` opt-out).
4. Allow code and documentation files containing `credential` or `secret` in filenames through `redact_batch()` in `safe_file()`, while continuing to block non-code/doc secrets configs (`credentials.json`, `secrets.yaml`, `.env`).
5. Support repeated `text:` filters and `group:project` in `query.py`/`search.py` (CLI `--by-project`, HTTP `group=project`, MCP `group_by_project`), plus TF-IDF cosine `similar_projects` (library, CLI `similar`, HTTP `/similar`, MCP `similar_projects`, TOON).

Execution authority: `SESSION_EXECUTION_AUTHORIZATION` recorded in [ai-antigravity.md](./ai-antigravity.md) from owner session continuation request.

## Acceptance criteria

- [x] AC-01: `.nlp2dsl/registry/environment.doql.less` is excluded from default `REPORT_PATHS` while `.nlp2dsl/registry/environment.json` remains indexed.
- [x] AC-02: Symlink org/repo aliases and sanitized `git remote origin` are captured in `profile` and queryable without duplicating canonical `projects` rows.
- [x] AC-03: `git-forge-sync` capability compiles in NL/DSL and `subactor-search index` refreshes intents by default unless `--skip-intents` is set.
- [x] AC-04: Code/doc files matching `*credential*` / `*secret*` are indexed through `redact_batch()`, while JSON/YAML/env files remain blocked.
- [x] AC-05: Repeated `text:` filters, `group:project` per-project grouping, and `similar_projects` work consistently across library, CLI, HTTP, and MCP interfaces with passing pytest and governance checks.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 72/100 |
| Complexity | L |
| Estimated effort | 69 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
