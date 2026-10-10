# Ticket 034: expand intent vocabulary for fleet tools and support compact toon output

- **ID**: ticket-034
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-10

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: expand intent vocabulary for fleet tools and support compact TOON output formatting for intent search and project search.
- Add new canonical capabilities to `VOCABULARY` in `subactor_search.intent_query`:
  - `nl-to-cmd`: Natural language to shell, CLI and domain-specific commands
  - `nl-to-uri`: Natural language to action URI and process routing
  - `pipeline-analysis`: Analyze, compose and validate processing pipelines and toolchains
  - `code-to-flow`: Extract control flow, call graphs and diagram visualizations from code
  - `semantic-retrieval`: Lexical and semantic retrieval of projects, code and declarations
- Bump `VERSION` in `subactor_search.intent_query` to `intent-vocabulary/v4`.
- Add compact TOON (`Token-Oriented Object Notation`) output serialization:
  - `format_toon` in `subactor_search.intent_search` for intent results.
  - `format_toon` in `subactor_search.search` for ask/search results.
  - `--toon` flag on CLI `intent` and `ask` commands.
  - `format=toon` query parameter in HTTP loopback server.
  - `format: "toon"` support in MCP server tools (`search_intents`, `search_projects`).
- Add tests in `tests/test_intent.py` and `tests/test_search.py` verifying new capabilities and TOON formatting.

## Acceptance criteria

- [x] AC-01: `VOCABULARY` in `intent_query.py` recognizes Polish and English queries for `nl-to-cmd`, `nl-to-uri`, `pipeline-analysis`, `code-to-flow`, `semantic-retrieval`.
- [x] AC-02: TOON serializer reduces token count and formats intent and search results cleanly for LLMs.
- [x] AC-03: CLI, HTTP, and MCP interfaces support `--toon` / `format=toon`.
- [x] AC-04: Full test suite passes (100% green) and `./project/governance-check.sh` reports 0 errors.

## Tracking boundary

Scoped strictly to `src/subactor_search/`, `tests/`, and ticket metadata.
