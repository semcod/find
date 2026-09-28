# Search snapshot core prototype

This is an experimental PyO3 library for batch discovery of repository HEAD,
Git directory/common-directory provenance, index paths, non-ignored untracked
paths, and regular-file sizes. It uses `gix` for local Git metadata and
`ignore` for untracked traversal. It never reads file contents.

Search does not import this crate. The existing Python layer still owns its
path/content allowlists, symlink safety policy, document byte/file budgets,
redaction, parsing, hashing, and database writes. A repository that cannot be
fully walked returns a coverage error; callers must not treat partial results
as complete.

Build and test from the repository root:

```sh
cargo test --manifest-path packages/search-snapshot-core/Cargo.toml
cargo build --release --manifest-path packages/search-snapshot-core/Cargo.toml
python3 packages/search-snapshot-core/benchmarks/compare_acquisition.py --sample-size 12 --repetitions 5
```

The benchmark compares the current Python Git metadata/path acquisition to
one in-process Rust batch call, with four workers on each side to match the
Search indexer. It checks exact parity before reporting timing and lists any
roots with incomplete coverage instead of silently accepting them. The result
is a bounded local sample, not an end-to-end Search speedup: file reads,
safety filtering, redaction, parsing, hashing, and SQLite work are outside the
timed region.

With equal four-worker limits and nine paired repetitions on Search and the
read-only Planfile Analyzer checkout, output matched exactly across 212 paths.
Python took a median 0.03928 s and launched eight Git subprocesses; Rust took
0.00874 s (4.50x faster for acquisition only). In the broader 12-repository
sample, 11 had complete traversal and exact parity across 8,451 paths: Python
took 0.88469 s, Rust 0.17147 s (5.16x). The twelfth root reported
`untracked_walk_incomplete` and was explicitly excluded. These figures do not
measure end-to-end indexing or justify changing runtime behavior by themselves.

The result supports further evaluation of the snapshot core as a shared
library candidate. Production integration and changes to another repository
require their own measured slice and ownership.

The fixture suite also verifies linked worktrees, symlink exclusion, nested
repository boundaries, candidate limits, and both SHA-1 and SHA-256 Git object
formats.
