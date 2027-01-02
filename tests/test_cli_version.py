"""CLI version flag tests for subactor-search and dune."""
from pathlib import Path
import subprocess
import sys

import pytest

from dune.__main__ import _resolve_version as dune_resolve_version, main as dune_main
from subactor_search.__main__ import _resolve_version, main

DUNE_MAIN = Path(__file__).resolve().parents[1] / "src" / "dune" / "__main__.py"


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_cli_version_flag(capsys, flag):
    with pytest.raises(SystemExit) as exc:
        main([flag])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert f"subactor-search {_resolve_version()}" in captured.out


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_dune_cli_version_flag(capsys, flag):
    with pytest.raises(SystemExit) as exc:
        dune_main([flag])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert f"dune {dune_resolve_version()}" in captured.out


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_dune_cli_version_subprocess(flag):
    result = subprocess.run(
        [sys.executable, "-I", str(DUNE_MAIN), flag],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.stdout.strip() == f"dune {dune_resolve_version()}"
