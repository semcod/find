"""CLI version flag tests for subactor-search."""
import pytest

from subactor_search.__main__ import _resolve_version, main


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_cli_version_flag(capsys, flag):
    with pytest.raises(SystemExit) as exc:
        main([flag])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert f"subactor-search {_resolve_version()}" in captured.out
