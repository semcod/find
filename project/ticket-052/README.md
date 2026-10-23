# Ticket 052: Consume code2llm.projection/v1 symbol projections for intent retrieval

- **ID**: ticket-052
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-23

## Goal and scope

Consume the bounded `code2llm.projection/v1` export (`code2llm -f projections`)
as another analyzer source for intent retrieval, mirroring the existing
code2schema.SchemaIR adapter: parse the schema-pinned catalog, surface symbol
provenance (`symbol`, `file`, `line`) as targets, mark it
`basis: analyzer_report` / `source_verified: false`, cap at MAX_RECORDS and
flag truncated catalogs instead of silently indexing a partial subset.

## Acceptance criteria

- [x] AC-01: `adapt()` maps `code2llm.projection/v1` records with explicit
  evidence and bounds; invalid/truncated inputs become explicit gaps.
- [x] AC-02: default report paths (`projections.json`,
  `code2llm_output/projections.json`) are indexed for intent retrieval and the
  FTS report allowlist without any opt-in search-intents.json.
- [x] AC-03: adapter version bumped (`intent-adapters/v6` → `v7`) so the
  reindex fingerprint rebuilds previously indexed projects.
- [x] AC-04: tests and the managed governance gate pass with 0 errors.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
