"""CLI entry point for the dune package."""

import argparse
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from pathlib import Path
from typing import Optional, Sequence


def _resolve_version() -> str:
    try:
        return _pkg_version("find")
    except PackageNotFoundError:
        version_file = Path(__file__).resolve().parents[2] / "VERSION"
        if version_file.is_file():
            return version_file.read_text(encoding="utf-8").strip()
        return "0.1.0"


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Main entry point for the dune package."""
    parser = argparse.ArgumentParser(prog="dune")
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {_resolve_version()}",
    )
    parser.parse_args(argv)
    print("Dune package is installed and working!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
