# Ticket 042: Fleet outdated dependencies scanning across ecosystems

- **ID**: ticket-042
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-10-11

## Goal and scope

Implement fleet-wide outdated dependency detection across projects in `subactor_search`:
1. **Manifest Extraction**:
   - Extract declared dependencies and version constraints from standard manifest files:
     - Python: `pyproject.toml` (PEP 621 `project.dependencies`, `project.optional-dependencies`, and Poetry `tool.poetry.dependencies`), `requirements*.txt`.
     - Node.js: `package.json` (`dependencies`, `devDependencies`, `peerDependencies`).
     - Rust: `Cargo.toml` (`[dependencies]`, `[dev-dependencies]`, `[workspace.dependencies]`).
2. **Registry Version Resolution**:
   - Query upstream package registries (PyPI JSON API, npm registry, crates.io API).
   - Classify update types: `major` (breaking), `minor` (features), `patch` (fixes).
   - Zero-dependency runtime (pure Python standard library: `urllib.request`, `json`, `concurrent.futures`, `re`, `tomllib`).
3. **Caching & Offline Resilience**:
   - Cache package versions on disk in platform cache dir (`~/.cache/subactor-search/package_versions_cache.json`) with configurable TTL (default: 24h).
   - Support `--offline` execution using cached versions without making network requests.
   - Graceful fallback on network timeout or registry error without failing fleet traversal.
4. **CLI & Programmatic API**:
   - Add `subactor-search outdated` CLI subcommand with:
     - `--root`: fleet directory (default: `~/github`)
     - `--project`: glob pattern filter (e.g. `semcod/*`)
     - `--ecosystem`: filter by ecosystem (`pypi`, `npm`, `cargo`, `all`)
     - `--type`: filter by update severity (`major`, `minor`, `patch`, `all`)
     - `--json`: machine-readable JSON output
     - `--toon`: compact Token-Oriented Object Notation output
     - `--summary`: high-level count and update breakdown
     - `--workers`: parallel network worker count (default: 8)
     - `--offline`: disable network access and rely on local cache
   - Expose `scan_outdated_dependencies` and `find_project_dependencies` in `subactor_search.outdated`.

## Acceptance criteria

- [x] AC-01: Manifest parser reliably extracts dependency specs from `pyproject.toml`, `requirements.txt`, `package.json`, and `Cargo.toml`.
- [x] AC-02: Version comparator identifies outdated dependencies and correctly categorizes `major`, `minor`, and `patch` bumps.
- [x] AC-03: Registry client queries PyPI, npm, and crates.io with persistent TTL caching and offline fallback.
- [x] AC-04: CLI `subactor-search outdated` supports `--project`, `--ecosystem`, `--type`, `--json`, `--toon`, and `--summary` flags.
- [x] AC-05: All tests pass with 0 errors and governance check passes with 0 warnings.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

