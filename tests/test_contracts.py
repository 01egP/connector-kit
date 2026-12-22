"""The layer rules of the frame hold: imports only go down, capabilities are independent, trees stands alone."""

from __future__ import annotations

import ast
from pathlib import Path

from importlinter.cli import lint_imports

PACKAGE = Path(__file__).parents[1] / "src" / "connector_kit"


def test_import_contracts() -> None:
    assert lint_imports(config_filename=str(PACKAGE.parents[1] / "pyproject.toml")) == 0


def test_trees_does_not_mention_the_package() -> None:
    """Belt and braces for the trees border: no import of connector_kit at all, even lazily."""
    for path in (PACKAGE / "capabilities" / "trees").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("connector_kit"), path
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("connector_kit") for a in node.names), path
