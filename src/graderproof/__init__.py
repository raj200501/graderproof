"""graderproof: mutation and metamorphic testing for agent-benchmark graders.

graderproof measures a grader's false-accept rate (validated spec-violating
variants of the reference solution that it passes) and false-reject rate
(validated spec-preserving variants that it fails), with evidence for every flag.
"""

import functools
from typing import TYPE_CHECKING

from graderproof.core import (
    Determinism,
    GraderRun,
    Task,
    Validation,
    ValidationStatus,
    Variant,
    VariantKind,
    canonical_json,
    determinism,
    sha256_text,
)

__all__ = [
    "Determinism",
    "GraderRun",
    "Task",
    "Validation",
    "ValidationStatus",
    "Variant",
    "VariantKind",
    "__version__",
    "canonical_json",
    "determinism",
    "sha256_text",
]


if TYPE_CHECKING:
    __version__: str
else:

    def __getattr__(name: str) -> str:
        """``graderproof.__version__``, read when first asked for.

        It is the installed distribution's version, from :mod:`importlib.metadata`, so
        pyproject.toml is its only source; a source tree on ``sys.path`` that was never
        installed reads its own pyproject.toml. It is read lazily because importing
        importlib.metadata takes tens of milliseconds, and the helper programs that run
        in the sandbox (``python -m graderproof._runners``) import this package at every
        start. Type checkers see only the ``__version__: str`` declaration, so any other
        missing name is still an error to them.
        """
        if name == "__version__":
            return _version()
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@functools.cache
def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version  # noqa: PLC0415 (lazy)

    try:
        return version("graderproof")
    except PackageNotFoundError:
        return _source_version()


def _source_version() -> str:
    """The version in the pyproject.toml of the source tree this package was loaded from,
    or ``0+unknown`` when there is none or it is not graderproof's."""
    import tomllib  # noqa: PLC0415 (only an uninstalled tree needs these)
    from pathlib import Path  # noqa: PLC0415

    unknown = "0+unknown"
    try:
        text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text("utf-8")
        project = tomllib.loads(text).get("project", {})
    except (OSError, ValueError):
        return unknown
    if project.get("name") != "graderproof":
        return unknown
    return str(project.get("version", unknown))
