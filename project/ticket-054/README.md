# Ticket 054: Select capability exemplars and explain improvement gaps (#72)

- **ID**: ticket-054
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-27

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: User-authorized cross-project intent improvement (`PLF-20321` / `PLF-20327`, Issue #72) after prerequisites `autogrammar/intract#10`, `autogrammar/todo2code#141`, and `semcod/redup#32` were delivered and merged.

## Goal and scope

Extend `subactor_search` intent, toolchain, and gap-diagnosis contracts with calibrated capability exemplar selection and improvement gap explanations over existing evidence adapters (`intract.scan/v1`, `t2c.capability-comparison/v1`, `redup.intent-duplication/v1`, `wellmanifest.dsl/manifest/v1` `diff-dsl`, and `Diagit` Git identity/currentness):
1. **`src/subactor_search/intent_adapters.py` & `src/subactor_search/intent_index.py`**:
   - Consume `intract.scan/v1` envelopes (`records`, `inputs`, `outputs`, `effects`, `forbidden`, `preconditions`, `validators`, `symbol_id`, `contract_hash`, `source_hash`, `source_binding`, `basis`) while preserving backward compatibility with legacy `intract-*.json` row lists.
   - Project `t2c.capability-comparison/v1` and `redup.intent-duplication/v1` artifacts and preserve `platform`, `license`, `behavioral_tests`, `runtime_verification`, and `intentional_divergences`.
2. **`src/subactor_search/intent_exemplars.py` & `src/subactor_search/intent_search.py`**:
   - Implement `select_capability_exemplars` (`subactor.search/exemplar-gap-policy/v1`, `policy_version="exemplar-gap-policy/v1"`) and integrate optional `cohort` evaluation into `search_intents`, `find_toolchains`, and `diagnose_pipeline_gap`.
   - Enforce explicitly named cohorts, filter by explicit capability, accepted intent, I/O (`declared` vs `inferred`), effects, platform/runtime, license, `diff-dsl` complementarity, and `Diagit` HEAD currentness.
   - Compute a 4D evidence vector (`declaration`, `implementation`, `behavioral_tests`, `runtime_verification`) where missing measurements remain `"unknown"`, and select Pareto-optimal exemplars (`pareto_exemplars`) without collapsing to a scalar maturity score.
   - Emit provenance-complete gap records with source/target revision, source/target hash, analyzer version, policy version, coverage, explanation, original requirement, and source/target references while preserving intentional differences.
3. **`tests/test_intent_exemplars.py`**:
   - Prove stale evidence rejection, deterministic ties, `no_capability_match`, `declared` vs `inferred` distinction, intentional difference preservation, named cohort enforcement, and no source writes.

## Acceptance criteria

- [x] AC-01: Extend current `intent` / `toolchain` / `diagnose-gap` contracts and consume `intract.scan/v1`, `t2c.capability-comparison/v1`, and `redup.intent-duplication/v1` without rebuilding the index or vendoring external analyzers.
- [x] AC-02: Filter explicitly named comparable cohorts by capability, accepted intent, I/O (`declared` vs `inferred`), effects, platform/runtime, license, `diff-dsl` complementarity, and `Diagit` Git identity/currentness.
- [x] AC-03: Return a 4D evidence vector (`declaration`, `implementation`, `behavioral_tests`, `runtime_verification`) with `"unknown"` for missing measurements and compute Pareto exemplar candidates (`pareto_exemplars`) or `no_exemplar` without a scalar maturity score.
- [x] AC-04: Include full source/target revision, source/target hash, analyzer version, policy version, coverage, explanation, original requirement, and source/target references in each gap while preserving intentional differences.
- [x] AC-05: Prove stale evidence rejection, deterministic ties, `no_capability_match`, `declared` vs `inferred` distinction, and no source writes in `tests/test_intent_exemplars.py`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
