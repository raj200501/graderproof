"""graderproof: mutation and metamorphic testing for agent-benchmark graders.

graderproof measures a grader's false-accept rate (validated spec-violating
variants of the reference solution that it passes) and false-reject rate
(validated spec-preserving variants that it fails), with evidence for every flag.

The audit pipeline is importable from the package root (``from graderproof import
Auditor, Runner, ...``; the README's "Use it as a library" shows the wiring). Those
names are imported on first use, like ``__version__``, so that the helper programs
that run in the sandbox, which import this package at every start, do not load them.
"""

import functools
import importlib
from typing import TYPE_CHECKING, Any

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

# The library API: each name and the module that defines it, imported on first use.
_LAZY = {
    "AuditConfig": "graderproof.audit",
    "Auditor": "graderproof.audit",
    "LocalSandbox": "graderproof.sandbox",
    "ModelClient": "graderproof.models",
    "ModelProposer": "graderproof.variants.model",
    "ModelReviewer": "graderproof.validate",
    "RequirementExtractor": "graderproof.validate",
    "Runner": "graderproof.run",
    "ToybenchAdapter": "graderproof.adapters.toybench",
    "best_sandbox": "graderproof.sandbox",
}

__all__ = [
    "AuditConfig",
    "Auditor",
    "Determinism",
    "GraderRun",
    "LocalSandbox",
    "ModelClient",
    "ModelProposer",
    "ModelReviewer",
    "RequirementExtractor",
    "Runner",
    "Task",
    "ToybenchAdapter",
    "Validation",
    "ValidationStatus",
    "Variant",
    "VariantKind",
    "__version__",
    "best_sandbox",
    "canonical_json",
    "determinism",
    "sha256_text",
]


if TYPE_CHECKING:
    from graderproof.adapters.toybench import ToybenchAdapter
    from graderproof.audit import AuditConfig, Auditor
    from graderproof.models import ModelClient
    from graderproof.run import Runner
    from graderproof.sandbox import LocalSandbox, best_sandbox
    from graderproof.validate import ModelReviewer, RequirementExtractor
    from graderproof.variants.model import ModelProposer

    __version__: str
else:

    def __getattr__(name: str) -> Any:
        """``graderproof.__version__`` and the library API, loaded when first asked for.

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
        if name in _LAZY:
            value = getattr(importlib.import_module(_LAZY[name]), name)
            globals()[name] = value
            return value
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
