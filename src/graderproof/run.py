"""Grader execution with content-addressed caching and a determinism pre-check.

The :class:`Runner` executes a solution plus grader through an adapter and a sandbox.
Results are cached by a content address over the adapter, the task, the solution
files, the probes, the sandbox backend, and the repetition index, so a run is never
repeated. Before any variant is graded, :meth:`Runner.precheck` runs the unmodified
reference ``k`` times: tasks whose grader does not pass the reference stably are
reported (flaky or rejecting the reference), never silently dropped.

An execution in which the sandbox could not start a command (a result with
``launch_failed`` set, see :mod:`graderproof.sandbox`) has no verdict. The runner raises
:class:`InfrastructureError` instead of returning it, so a broken sandbox is never scored
as the grader rejecting the reference or a variant.
"""

from __future__ import annotations

import functools
import hashlib
import json
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from graderproof.adapters import Adapter, Execution
from graderproof.core import Determinism, Task, canonical_json, determinism, sha256_text
from graderproof.sandbox import ExecResult, Limits, Sandbox


@functools.cache
def package_fingerprint() -> str:
    """SHA-256 over every source file of the installed graderproof package."""
    root = Path(__file__).resolve().parent
    h = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        h.update(path.relative_to(root).as_posix().encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


@functools.cache
def sandbox_version(backend: str) -> str:
    """Version string of the sandbox tool behind ``backend`` (empty if unknown)."""
    tool = {"bwrap": "bwrap", "unshare-netns": "unshare"}.get(backend)
    if tool is None or shutil.which(tool) is None:
        return ""
    proc = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)
    return (proc.stdout or proc.stderr).strip().splitlines()[0] if proc.returncode == 0 else ""


def infrastructure_failure(result: Execution) -> bool:
    """Whether an execution failed to start in the sandbox (never cached)."""
    for status, err in (
        (result.grade.exit_status, result.grade.stderr),
        (result.outcome.exit_status, result.outcome.stderr),
    ):
        if status == 127 or "bwrap:" in err or "could not start" in err:
            return True
    return False


class SandboxPolicyError(RuntimeError):
    """A task needs a stronger sandbox than the one available."""


class InfrastructureError(RuntimeError):
    """The sandbox could not start a command, so the execution has no verdict.

    ``detail`` is the last line the sandbox tool printed (or the exit status).
    """

    def __init__(self, task_key: str, result: ExecResult) -> None:
        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        self.task_key = task_key
        self.backend = result.backend
        self.detail = lines[-1] if lines else f"exit status {result.exit_status}"
        super().__init__(
            f"{task_key}: the {self.backend} sandbox could not start a command "
            f"({self.detail}); nothing was scored"
        )


class _LaunchWatch:
    """Passes each run to ``inner`` and keeps the results whose command never started."""

    def __init__(self, inner: Sandbox) -> None:
        self.inner = inner
        self.name = inner.name
        self.isolates_writes = inner.isolates_writes
        self.failed: list[ExecResult] = []

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: Limits | None = None,
    ) -> ExecResult:
        """Run through the wrapped sandbox, noting a launch failure."""
        result = self.inner.run(argv, cwd, writable, readonly, env, limits)
        if result.launch_failed:
            self.failed.append(result)
        return result


@dataclass
class Runner:
    """Executes solutions and graders for one adapter in one sandbox."""

    adapter: Adapter
    sandbox: Sandbox
    cache_dir: Path | None = None
    limits: Limits | None = None
    executions: int = field(default=0, init=False)
    cache_hits: int = field(default=0, init=False)

    def check_policy(self, task: Task) -> None:
        """Third-party tasks need a sandbox that isolates writes (section 8)."""
        if not self.sandbox.isolates_writes and not task.metadata.get("trusted_local"):
            raise SandboxPolicyError(
                f"{task.key}: third-party task needs a write-isolating sandbox, "
                f"have {self.sandbox.name}"
            )

    def key(
        self,
        task: Task,
        solution: Mapping[str, str],
        probes: Sequence[Mapping[str, Any]],
        index: int,
    ) -> str:
        """Content address of one execution.

        It covers the code and environment that produce the execution, not only its
        inputs: the graderproof package source, the sandbox backend and its version,
        the resource limits, and the adapter's extra environment (DECISIONS.md D25).
        """
        return sha256_text(
            canonical_json(
                {
                    "adapter": self.adapter.name,
                    "task": task.content_hash(),
                    "solution": dict(solution),
                    "probes": [dict(p) for p in probes],
                    "backend": self.sandbox.name,
                    "sandbox_version": sandbox_version(self.sandbox.name),
                    "limits": None if self.limits is None else repr(self.limits),
                    "extra_env": dict(sorted(getattr(self.adapter, "extra_env", {}).items())),
                    "package": package_fingerprint(),
                    "index": index,
                }
            )
        )

    def execute(
        self,
        task: Task,
        solution: Mapping[str, str],
        probes: Sequence[Mapping[str, Any]] = (),
        index: int = 0,
        variant_id: str | None = None,
    ) -> Execution:
        """One execution, served from the cache when present.

        Raises :class:`InfrastructureError` when the sandbox could not start the solution,
        the grader, or a probe; such an execution is neither returned nor cached.
        """
        self.check_policy(task)
        key = self.key(task, solution, probes, index)
        path = self.cache_dir / key[:2] / f"{key}.json" if self.cache_dir else None
        if path is not None and path.exists():
            self.cache_hits += 1
            return Execution.from_dict(json.loads(path.read_text()))
        watch = _LaunchWatch(self.sandbox)
        result = self.adapter.execute(
            task, solution, watch, probes, self.limits, variant_id=variant_id
        )
        self.executions += 1
        if watch.failed:
            raise InfrastructureError(task.key, watch.failed[0])
        if path is not None and not infrastructure_failure(result):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result.to_dict(), sort_keys=True))
        return result

    def repeat(
        self,
        task: Task,
        solution: Mapping[str, str],
        k: int,
        probes: Sequence[Mapping[str, Any]] = (),
        variant_id: str | None = None,
        start: int = 0,
    ) -> list[Execution]:
        """``k`` independent executions (repetition indices ``start`` to ``start + k - 1``)."""
        return [
            self.execute(task, solution, probes, index=i, variant_id=variant_id)
            for i in range(start, start + k)
        ]

    def precheck(
        self, task: Task, k: int, probes: Sequence[Mapping[str, Any]] = ()
    ) -> tuple[Determinism, list[Execution]]:
        """Grade the unmodified reference ``k`` times and classify the grader's behavior."""
        runs = self.repeat(task, task.reference_solution, k, probes)
        return determinism([r.grade for r in runs]), runs
