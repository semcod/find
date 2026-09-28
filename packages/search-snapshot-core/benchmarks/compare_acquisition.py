#!/usr/bin/env python3
"""Compare the current Search Git acquisition with the Rust batch prototype."""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


PACKAGE = Path(__file__).resolve().parents[1]
REPOSITORY = PACKAGE.parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from subactor_search import indexer  # noqa: E402


def load_extension():
    libraries = sorted((PACKAGE / "target" / "release").glob("libsearch_snapshot_core*.so"))
    library = libraries[0] if libraries else None
    if library is None:
        subprocess.run(
            ["cargo", "build", "--manifest-path", str(PACKAGE / "Cargo.toml"), "--release"],
            check=True,
        )
        libraries = sorted((PACKAGE / "target" / "release").glob("libsearch_snapshot_core*.so"))
        library = libraries[0] if libraries else None
    if library is None:
        raise RuntimeError("Cargo did not produce the PyO3 extension library")
    loader = importlib.machinery.ExtensionFileLoader("search_snapshot_core", str(library))
    spec = importlib.util.spec_from_loader("search_snapshot_core", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def roots_from_home(limit: int) -> list[Path]:
    root = Path.home() / "github"
    _, projects = indexer.discover(root, organizations=("semcod", "subactor", "autogrammar"))
    return [path.resolve() for _, path in projects[:limit]]


def regular_candidate_paths(root: Path, paths: list[str]) -> list[str]:
    accepted = []
    for relative in paths:
        path = Path(relative)
        if path.is_absolute() or ".." in path.parts:
            continue
        current = root
        try:
            for part in path.parts:
                current = current / part
                if current.is_symlink():
                    break
            else:
                if current.is_file():
                    accepted.append(path.as_posix())
        except OSError:
            continue
    return sorted(set(accepted))


def python_snapshot(root: Path) -> dict:
    root = root.resolve(strict=True)
    indexer.git(root, "rev-parse", "--git-dir", cap=16_384)
    try:
        head = indexer.git(root, "rev-parse", "--verify", "HEAD", cap=256).decode().strip()
    except ValueError:
        head = None
    raw_paths = indexer.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    paths = raw_paths.decode("utf-8", "replace").split("\0")
    paths = regular_candidate_paths(root, [path for path in paths if path])
    provenance = indexer.checkout_provenance(root)
    return {
        "root": str(root),
        "head": head,
        "git_common_dir": str(Path(provenance["git_common_dir"]).resolve()),
        "checkout_kind": provenance["kind"],
        "paths": paths,
    }


def rust_snapshot(module, roots: list[Path], max_candidates: int) -> list[dict]:
    snapshots = module.snapshot_batch([str(root) for root in roots], max_candidates, 4)
    normalized = []
    for snapshot in snapshots:
        normalized.append(
            {
                "root": snapshot.root,
                "head": snapshot.head,
                "git_common_dir": str(Path(snapshot.git_common_dir).resolve())
                if snapshot.git_common_dir
                else None,
                "checkout_kind": snapshot.checkout_kind,
                "paths": list(snapshot.paths),
                "errors": list(snapshot.errors),
            }
        )
    return normalized


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", action="append", type=Path, help="repository root; repeat to set a fixed sample")
    parser.add_argument("--sample-size", type=int, default=12)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--max-candidates", type=int, default=20_000)
    args = parser.parse_args()
    if args.sample_size < 1 or args.repetitions < 1 or args.max_candidates < 1:
        parser.error("sample size, repetitions and candidate limit must be positive")

    candidates = [root.resolve(strict=True) for root in args.root] if args.root else roots_from_home(args.sample_size)
    if not candidates:
        parser.error("no repositories discovered; pass one or more --root values")
    module = load_extension()
    probe = rust_snapshot(module, candidates, args.max_candidates)
    excluded = [
        {"root": item["root"], "errors": item["errors"]}
        for item in probe
        if item["errors"]
    ]
    roots = [Path(item["root"]) for item in probe if not item["errors"]]
    if not roots:
        parser.error("all candidate repositories returned coverage errors")

    python_seconds = []
    rust_seconds = []
    python_calls = 0
    python_calls_lock = threading.Lock()
    original_run = indexer.subprocess.run

    def counted_run(*argv, **kwargs):
        nonlocal python_calls
        with python_calls_lock:
            python_calls += 1
        return original_run(*argv, **kwargs)

    indexer.subprocess.run = counted_run
    try:
        oracle = None
        prototype = None
        for _ in range(args.repetitions):
            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=4) as executor:
                current = list(executor.map(python_snapshot, roots))
            python_seconds.append(time.perf_counter() - start)
            start = time.perf_counter()
            candidate = rust_snapshot(module, roots, args.max_candidates)
            rust_seconds.append(time.perf_counter() - start)
            oracle = current
            prototype = candidate
    finally:
        indexer.subprocess.run = original_run

    if oracle is None or prototype is None:
        raise RuntimeError("benchmark produced no result")
    mismatches = []
    for expected, actual in zip(oracle, prototype, strict=True):
        fields = ("root", "head", "git_common_dir", "checkout_kind", "paths")
        differences = [field for field in fields if expected[field] != actual[field]]
        if differences or actual["errors"]:
            mismatches.append({"root": expected["root"], "fields": differences, "errors": actual["errors"]})
    if mismatches:
        print(json.dumps({"parity": False, "mismatches": mismatches[:10]}, indent=2))
        return 2

    python_median = statistics.median(python_seconds)
    rust_median = statistics.median(rust_seconds)
    print(
        json.dumps(
            {
                "parity": True,
                "requested_repositories": len(candidates),
                "repositories": len(roots),
                "excluded_repositories_with_coverage_errors": excluded,
                "candidate_paths": sum(len(item["paths"]) for item in oracle),
                "repetitions": args.repetitions,
                "python_subprocesses_per_repetition": python_calls // args.repetitions,
                "python_median_seconds": round(python_median, 6),
                "rust_batch_median_seconds": round(rust_median, 6),
                "speedup": round(python_median / rust_median, 3) if rust_median else None,
                "python_seconds": [round(value, 6) for value in python_seconds],
                "rust_seconds": [round(value, 6) for value in rust_seconds],
                "scope": "Git metadata and regular-file candidate enumeration only; Search safety, content reads, redaction, parsing and SQL are excluded.",
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
