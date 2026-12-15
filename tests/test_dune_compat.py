"""Contract of the Dune package that shipped in find 0.1.62."""
import ast
from pathlib import Path
import subprocess
import sys


DUNE = Path(__file__).resolve().parents[1] / "src" / "dune"


def test_legacy_modules_and_public_imports():
    modules = {p.stem: ast.parse(p.read_text(encoding="utf-8")) for p in DUNE.glob("*.py")}
    assert set(modules) == {
        "__init__", "__main__", "config_generator", "genconfig", "interactive_dune",
        "interactive_mapper", "llm_analyzer", "processor_engine", "smart_env_manager",
        "task_validator",
    }
    exports = {
        alias.name
        for node in modules["__init__"].body
        if isinstance(node, ast.ImportFrom) and node.level == 1
        for alias in node.names
    }
    assert exports == {
        "ConfigGenerator", "InteractiveMapper", "ProcessorEngine",
        "SmartEnvManager", "TaskValidator",
    }
    for tree in modules.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in modules:
                assert node.level == 1, node.module


def test_legacy_command_output():
    result = subprocess.run(
        [sys.executable, "-I", str(DUNE / "__main__.py")],
        check=True, capture_output=True, text=True, timeout=15,
    )
    assert result.stdout.strip() == "Dune package is installed and working!"
