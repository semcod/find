# Ticket 023: Integrate measured Rust snapshot and secret redaction

- **ID**: ticket-023
- **Owner**: agent:codex (user authorized execution and publication)
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-09-28

## Goal and scope

Integrate the existing `search-snapshot-core` Rust/PyO3 batch API into Search
index acquisition and move the measured redaction hot path into that batch
boundary. Keep Python as a compatible fallback whenever the extension is
unavailable or Rust reports incomplete coverage. The implementation must
preserve exact document and secret-redaction results while improving measured
whole-refresh time.

## Acceptance criteria

- [x] AC-01: Rust redaction matches Python output byte-for-byte for current
  indexed documents and adversarial fixtures; no secret material is emitted.
- [x] AC-02: Search uses one batched Rust snapshot/redaction boundary when
  available, and falls back to the existing Python path on import, coverage,
  or per-repository errors without losing repositories or documents.
- [x] AC-03: Paired end-to-end acquisition/refresh measurements show exact
  normalized output parity and at least 1.5x median speedup on the bounded
  complete-repository sample; incomplete Rust coverage is reported and routed
  through fallback.
- [x] AC-04: Rust and Python tests, lint, formatting, governance and stack
  checks pass; dependency and rollback budgets remain within intent.

## Delivery notes

The user explicitly authorized execution, tests, push and merge via the
repository's protected local delivery process. Merge authority still requires
fresh exact-head trusted validation and approval receipts. Do not change
Search's document schema, SQLite schema, ranking behavior, public API, or
redaction semantics in this ticket. Do not edit dependency manifests owned by
the governance workstream without resolving that path ownership first.
