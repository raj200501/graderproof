"""``graderproof.__version__`` comes from pyproject.toml alone (CQ-17).

Installed, it is the distribution's metadata version; from a source tree that was never
installed, it is that tree's pyproject.toml version. It is read lazily, so the helper
programs that run in the sandbox do not import importlib.metadata.
"""

from __future__ import annotations

import importlib.metadata
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import graderproof

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def run_python(code: str, *flags: str) -> str:
    proc = subprocess.run(
        [sys.executable, *flags, "-c", code], capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


def test_version_is_the_installed_metadata_version() -> None:
    assert graderproof.__version__ == importlib.metadata.version("graderproof")
    assert graderproof.__version__ == PROJECT["version"]
    from graderproof import __version__  # the import form callers use

    assert __version__ == graderproof.__version__
    with pytest.raises(AttributeError):
        _ = graderproof.no_such_attribute  # type: ignore[attr-defined]  # missing on purpose


def test_without_metadata_the_version_is_read_from_the_source_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def not_installed(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", not_installed)
    assert graderproof._version.__wrapped__() == PROJECT["version"]


PYPROJECTS = {
    "graderproof": ('[project]\nname = "graderproof"\nversion = "9.9.9"\n', "9.9.9"),
    "other project": ('[project]\nname = "other"\nversion = "1.0"\n', "0+unknown"),
    "no version": ('[project]\nname = "graderproof"\n', "0+unknown"),
    "not toml": ("[project\n", "0+unknown"),
    "none": (None, "0+unknown"),
}


def source_tree(root: Path, pyproject: str | None) -> Path:
    tree = root / "tree"
    (tree / "src").mkdir(parents=True)
    if pyproject is not None:
        (tree / "pyproject.toml").write_text(pyproject)
    return tree


@pytest.mark.parametrize("case", sorted(PYPROJECTS))
def test_a_source_tree_version_comes_from_its_own_pyproject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    text, want = PYPROJECTS[case]
    package = source_tree(tmp_path, text) / "src" / "graderproof"
    monkeypatch.setattr(graderproof, "__file__", str(package / "__init__.py"))
    assert graderproof._source_version() == want


def test_an_uninstalled_source_tree_in_a_fresh_interpreter(tmp_path: Path) -> None:
    tree = source_tree(tmp_path, PYPROJECTS["graderproof"][0])
    shutil.copytree(ROOT / "src" / "graderproof", tree / "src" / "graderproof")
    code = (
        f"import sys; sys.path.insert(0, {str(tree / 'src')!r})\n"
        "import importlib.metadata, graderproof\n"
        "try:\n"
        "    importlib.metadata.version('graderproof')\n"
        "    installed = 'yes'\n"
        "except importlib.metadata.PackageNotFoundError:\n"
        "    installed = 'no'\n"
        "print(installed, graderproof.__version__, graderproof.__file__, sep='|')\n"
    )
    # -S leaves site-packages, and with it the installed distribution, off sys.path.
    installed, version, path = run_python(code, "-S").split("|")
    assert installed == "no" and path.startswith(str(tree))
    assert version == "9.9.9"


def test_sandbox_helpers_do_not_import_package_metadata() -> None:
    code = "import sys, graderproof._runners; print('importlib.metadata' in sys.modules)"
    assert run_python(code) == "False"


def test_sandbox_helpers_do_not_import_the_audit_pipeline() -> None:
    """The library API is exported lazily (CQ-16): a sandbox helper loads none of it."""
    code = (
        "import sys, graderproof._runners; "
        "print(any(m in sys.modules for m in graderproof._LAZY.values()))"
    )
    assert run_python(code) == "False"


@pytest.mark.parametrize("name", sorted(graderproof._LAZY))
def test_each_library_name_is_the_defining_modules_object(name: str) -> None:
    import importlib

    module = importlib.import_module(graderproof._LAZY[name])
    assert getattr(graderproof, name) is getattr(module, name)
    assert name in graderproof.__all__


def test_an_unknown_name_is_still_an_attribute_error() -> None:
    misspelled = "Auditer"  # type checkers reject graderproof.Auditer outright
    with pytest.raises(AttributeError, match="no attribute 'Auditer'"):
        getattr(graderproof, misspelled)
