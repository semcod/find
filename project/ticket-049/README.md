# Ticket 049: harden and test autoupdate lifecycle and http server error boundaries

- **ID**: ticket-049
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Harden and provide exhaustive test coverage for the autoupdate notification system and HTTP server error boundaries:
1. **Autoupdate Testing & Hardening (`autoupdate.py`)**:
   - Test version comparison `_is_newer` with standard packaging and simple numeric fallback.
   - Verify `_get_cache_dir` behavior with custom `XDG_CACHE_HOME` and default fallback.
   - Test `_spawn_detached_check` process invocation.
   - Test `check_for_updates` lifecycle:
     - Immediate suppression under `CI` or `NO_AUTOUPDATE` environment variables.
     - Graceful handling of missing package metadata (`PackageNotFoundError`).
     - Fresh cache skipping network query.
     - Stale cache triggering background check.
     - Notice emission on `sys.stderr` when a newer version is cached.
     - Resilience against corrupted cache files and exceptions.
2. **HTTP Server Error Boundary Verification (`__main__.py`)**:
   - Test 404 responses on unknown routes and non-existent endpoints.
   - Test 400 responses on missing required parameters across `/pipeline/validate`, `/pipeline/simulate`, `/pipeline/diagnose`, and `/intent/extract`.
   - Test `POST /pipeline/validate` and `POST /pipeline/simulate` payload length constraints (rejecting negative or oversized Content-Length).
   - Test `POST` on non-pipeline routes returning 404.
3. **Verification**:
   - All tests pass with full suite execution and `GOV-PASS` governance check.

## Acceptance criteria

- [x] AC-01: `_is_newer` and version comparison heuristics are thoroughly tested.
- [x] AC-02: `check_for_updates` lifecycle, cache invalidation, and stderr notices are fully tested.
- [x] AC-03: HTTP server 400/404 error boundaries and Content-Length constraints are verified.
- [x] AC-04: Test coverage for `autoupdate.py` reaches >= 90%.
- [x] AC-05: All test suites pass and governance check passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
