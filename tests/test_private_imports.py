"""No graderproof module imports another module's private names (CQ-17).

A private name (one leading underscore) is free to change with its own module; a helper
two modules share belongs in a public place. Private modules such as
``graderproof._runners`` are modules, not names, and may be imported.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def private_imports(path: Path) -> list[str]:
    """``module.name`` for each private name ``path`` imports from graderproof."""
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        if node.module.split(".")[0] != "graderproof":
            continue
        for alias in node.names:
            name = alias.name
            if not name.startswith("_") or name.startswith("__"):
                continue
            target = SRC.joinpath(*node.module.split("."), name)
            if not target.with_suffix(".py").is_file() and not (target / "__init__.py").is_file():
                found.append(f"{node.module}.{name}")
    return found


def test_no_module_imports_a_private_name_of_another() -> None:
    package = SRC / "graderproof"
    found = {p.relative_to(SRC).as_posix(): private_imports(p) for p in package.rglob("*.py")}
    assert {path: names for path, names in sorted(found.items()) if names} == {}


def test_the_scan_sees_private_names_and_allows_private_modules(tmp_path: Path) -> None:
    module = tmp_path / "m.py"
    module.write_text(
        "from graderproof import _runners, __version__\n"
        "from graderproof.validate import clip, _hidden\n"
        "from os import _exit\n"
    )
    assert private_imports(module) == ["graderproof.validate._hidden"]
