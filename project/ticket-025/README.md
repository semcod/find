# Ticket 025: Declared intent artifacts and NLPBridge catalogs

- **ID**: ticket-025
- **Owner**: codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION

SESSION_EXECUTION_AUTHORIZATION: user requested continuation, improvements and protected merge. Owns Planfile STARTER-028 (#37), bounded progress on STARTER-027/#36 and STARTER-030/#39. NLPBridge producer shape inspected at autogrammar/nlpbridge@a5d0426bce9766fc329c65873e256100f1f7e4e3.

- [x] AC-01: Explicit bounded nested artifact declarations preserve citation paths and hashes.
- [x] AC-02: Unsupported configuration, traversal, symlink, missing/oversize sources fail visibly without executing scanned code.
- [x] AC-03: Changing/removing declarations invalidates snapshots and removes stale records.
- [x] AC-04: NLPBridge catalogs expose declared schema I/O kinds, effects, URI and schema digests separately from inferred capabilities; no runtime verification claim.
- [ ] AC-05: Full tests/governance and independent protected publication bind the final head.

## Usage and limits

A repository may opt in with `search-intents.json`:

```json
{"schema":"subactor-search.intent-sources/v1","sources":[
  {"path":"docs/analysis/intract-scan.json"},
  {"path":"contracts/catalog.json","format":"nlpbridge-catalog"}
]}
```

Existing root artifacts remain defaults. The configuration admits at most 16 explicit relative JSON paths, is bounded to 16 KiB, rejects unknown fields/formats and duplicate keys, and never expands globs or runs scanned code. Artifact limits remain 4 MiB per JSON file, 8 MiB admitted content per project and 512 records. Coverage records missing/unsafe/malformed/oversize sources and configuration hashes. Changing or removing declarations invalidates the index.

NLPBridge JSON catalogs expose declared operation URIs, schema type names, field names, effects and schema digests. Reported contract digests are unverified provenance; structural projection does not certify JSON Schema validity or runtime behavior. Capability and semantic I/O inference remain explicit separate fields. Array and operations-object catalogs are supported; JSONL/SQLite are outside this slice.

## Validation

New tests against immutable base 87a6df0: 26 failing assertions and 2 errors reproduce the missing source feature. Final complete suite: 88 passed, 1 optional Rust test skipped, 158 subtests passed; managed governance: 0 errors and 0 warnings. Tests cover opt-in behavior, exact source citations, unchanged-snapshot reuse, removal, traversal/invalid configuration, symlinks, invalid UTF-8, per-file and aggregate bounds, candidate/duplicate catalog rejection, schema digests and declared/inferred I/O separation. Independent protected publication remains pending and must bind the exact final head.
