# Error Catalog — semcod/find

Consumer error catalog required by the `wellmanifest/logs` standard for `semcod/find`.

## Operational Error Surface

Operational error handling across `src/find/`, `src/subactor_search/` (SQLite FTS5 indexing, `ask` / `projects` / intent search adapters), and `src/dune/` (configuration generation and validation) surfaces standard Python exceptions and CLI non-zero exit diagnostics rather than custom structured error codes.

## Emitted Structured Error Codes

| Code | Runbook | Summary |
| --- | --- | --- |

## Runbook Registration Rule

Per `wellmanifest/logs`, whenever `src/find/`, `src/subactor_search/`, or `src/dune/` introduces a custom structured error code `{CODE}`, register it in the table above with a corresponding `errors/{CODE}.md` runbook.
