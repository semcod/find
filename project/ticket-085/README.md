# Ticket 085: Use ApiFit for bounded bilingual ask intents

- **ID**: ticket-085
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

Resolve explicit read-only requests via ApiFit and bind the selected operation to the existing native parser. Keep unsupported language on the existing path. Test with and without the private package.

SESSION_EXECUTION_AUTHORIZATION: user requested ApiFit as a dependency in Semcod ask pilots, testing and quality improvements.

## Acceptance criteria

- [x] AC-01: Use the ApiFit library as a pinned optional pilot dependency for exact Polish and English queries.
- [x] AC-02: Keep native DSL and negation handling, verify operation allowlists and behavior without the dependency.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Verification

237 tests and 195 subtests passed with one existing skip. The baseline was 232 and 195 with one skip. Verified all 17 phrases across four topics, including a real installed CLI lookup in a synthetic index. Wellman reports existing repository setup gaps in error catalog, checkout lease projection and POA.

Both modes retain the host execution boundary. For the optional Python
3.11+ environment, install the host and the pinned dependency from the
approved wheel directory using the instructions in tests/apifit/requirements.txt.
The profile validated against the WellManifest NL-API registry schema.
