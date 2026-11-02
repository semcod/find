# Ticket 055: Search: aktualny stan zadania obok deklaracji z glownego checkoutu

- **ID**: ticket-055
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-11-02

## Authorization

`SESSION_EXECUTION_AUTHORIZATION`: User-authorized ecosystem improvement (`PLF-21686`, Step SE2) to add optional task lifecycle projection alongside declared statuses in `semcod/search`.

## Goal and scope

Add task lifecycle projection to search results for task documents (`project/ticket-*/README.md`):
1. **`src/subactor_search/task_lifecycle.py`**:
   - Parse declared task status from ticket README headers (`IN_PROGRESS`, `BLOCKED`, `PLAN`, `DONE`, `EDIT`, etc.).
   - Reconcile declared status against verified evidence (terminal receipts in `.subactor/receipts/` or state store, active leases in `.subactor/leases/`, and worktree intents).
   - Distinguish `declared_status` from `observed_lifecycle` (`merged`, `in_progress`, `ready`, `blocked`, `unknown`).
   - Match terminal receipts to exact repository, ticket, and head SHA; reject mismatches, stale data, and conflicts as `unknown`.
   - Never claim ownership, remove worktrees, or mutate Planfile.
2. **`src/subactor_search/search.py`**:
   - In `ask()`, optionally project task lifecycle on task evidence items, separating declared from observed status.
   - Include observed source, observation timestamp, and associated head SHA.
   - Update limitations to reflect lifecycle projection.
3. **`src/subactor_search/indexer.py`**:
   - Explicitly document lifecycle projection support in task coverage metadata.
4. **`tests/test_task_lifecycle.py`**:
   - Test historical `IN_PROGRESS` after merge with terminal receipt.
   - Test active lease vs unleased ticket.
   - Test receipt repository, ticket, or head mismatch resolving to `unknown`.
   - Test ticket in worktree / SQLite unseen in primary.
   - Test that search does not mutate repositories, worktrees, or Planfile.

## Acceptance criteria

- [x] AC-01: Wynik rozdziela declared_status od observed_lifecycle oraz podaje źródło, czas obserwacji i powiązany HEAD.
- [x] AC-02: Terminalny kwit musi pasować do repo/ticket/head; konflikt, brak dostępu i stare dane pozostają unknown.
- [x] AC-03: Test obejmuje historyczny IN_PROGRESS po scaleniu oraz ticket w SQLite/worktree niewidoczny w primary; pokrycie jest jawne.
- [x] AC-04: Indeks nie przyznaje ownership, nie usuwa worktree i nie aktualizuje Planfile; ograniczona projekcja nie przebudowuje całej floty na zapytanie.
