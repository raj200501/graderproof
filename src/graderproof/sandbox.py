"""Sandboxed execution for solutions, graders, and checks.

Third-party code (graders, task repositories, benchmark scripts) never runs directly
on the host. Backends, strongest first:

* :class:`BwrapSandbox`: bubblewrap with a read-only root, writable bind mounts only
  for the workspace, no network, private PID/IPC/UTS namespaces, a tmpfs ``/tmp``, and
  the home directory, the repository's private/ directory, other home directories,
  ``/root`` and ``/run`` hidden; on a root host the child runs as an unprivileged user
  (DECISIONS.md D48). It is the only backend that isolates writes, so third-party
  tasks and confirmatory runs need it;
* :class:`UnshareSandbox`: a user and network namespace (no network, but no write
  isolation), acceptable only for tasks you wrote yourself;
* :class:`LocalSandbox`: no isolation beyond the scrubbed environment and limits, for
  tasks you wrote yourself (tests, the demo fallback, ``--sandbox local``).

Every backend runs the child with a scrubbed environment (no tokens, API keys, SSH
agent, or cloud credentials; ``GIT_CONFIG_NOSYSTEM=1``, ``GIT_CONFIG_GLOBAL=/dev/null``)
and POSIX resource limits.

A result whose command never started has ``launch_failed`` set: the sandbox binary was
missing, or bubblewrap, setpriv, or unshare failed to set up the sandbox (an error line
from the tool, confirmed by rerunning the same setup with ``true`` as the child). Such
a result carries no verdict; :class:`graderproof.run.Runner` refuses to score it. An
exit status alone (127, for example) never marks a launch failure, because a solution
may exit with any status.
"""

from __future__ import annotations

import dataclasses
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
NOBODY = 65534  # the unprivileged uid and gid a root host's sandboxed child runs as (D48)
HOMES_ROOT = Path("/home")
HOST_EXTRAS = (Path("/root"), Path("/run"))


@dataclass(frozen=True)
class Limits:
    """Resource limits for one sandboxed process."""

    timeout_s: float = 60.0
    cpu_s: int = 120
    memory_mb: int = 4096
    file_size_mb: int = 256
    output_bytes: int = 200_000


@dataclass(frozen=True)
class ExecResult:
    """Outcome of one sandboxed process."""

    exit_status: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool
    backend: str
    launch_failed: bool = False
    """The sandbox could not start the command at all, so there is no verdict."""


def scrubbed_env(home: Path, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """A minimal environment for untrusted children: no credentials of any kind."""
    env = {
        "PATH": SAFE_PATH,
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "TMPDIR": "/tmp",
    }
    if extra:
        env.update(extra)
    return env


def apply_limits(
    limits: Limits,
    setrlimit: Callable[[int, tuple[int, int]], None] = resource.setrlimit,
    platform: str = sys.platform,
) -> None:
    """Set the child's resource limits; a limit that cannot be set raises.

    One exception: macOS refuses an address-space limit below a process's current
    virtual size, which there includes large shared reservations, and does not enforce
    one anyway, so on macOS the memory limit is skipped. Only the local backend runs
    there (bubblewrap and network namespaces are Linux), and only for this project's own
    tasks: third-party tasks are refused without write isolation (SECURITY.md).
    """
    setrlimit(resource.RLIMIT_CPU, (limits.cpu_s, limits.cpu_s))
    mem = limits.memory_mb * 1024 * 1024
    try:
        setrlimit(resource.RLIMIT_AS, (mem, mem))
    except (ValueError, OSError):
        if platform != "darwin":
            raise
    fsize = limits.file_size_mb * 1024 * 1024
    setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    setrlimit(resource.RLIMIT_CORE, (0, 0))


def _limit_resources(limits: Limits) -> Callable[[], None]:
    def apply() -> None:  # pragma: no cover - runs in the forked child
        os.setsid()
        apply_limits(limits)

    return apply


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[truncated {len(text) - limit} chars]"


def execute(cmd: Sequence[str], env: Mapping[str, str], limits: Limits, backend: str) -> ExecResult:
    """Run a fully built command with limits and a timeout; never raises on child failure."""
    start = time.monotonic()
    launch_failed = False
    try:
        proc = subprocess.run(
            list(cmd),
            env=dict(env),
            capture_output=True,
            timeout=limits.timeout_s,
            preexec_fn=_limit_resources(limits),
            check=False,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        status, timed_out = proc.returncode, False
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", errors="replace")
        err = (exc.stderr or b"").decode("utf-8", errors="replace")
        status, timed_out = 124, True
    except OSError as exc:
        out, err, status, timed_out = "", f"could not start {cmd[0]}: {exc}", 127, False
        launch_failed = True
    except subprocess.SubprocessError as exc:  # the child failed to set its limits
        out, status, timed_out = "", 127, False
        err = f"could not start {cmd[0]}: setting its resource limits failed ({exc})"
        launch_failed = True
    return ExecResult(
        exit_status=status,
        stdout=_truncate(out, limits.output_bytes),
        stderr=_truncate(err, limits.output_bytes),
        duration_s=time.monotonic() - start,
        timed_out=timed_out,
        backend=backend,
        launch_failed=launch_failed,
    )


def tool_error(stderr: str, tools: Sequence[str]) -> bool:
    """Whether a line of ``stderr`` is an error message of one of ``tools`` (``tool: ...``)."""
    prefixes = tuple(f"{t}: " for t in tools)
    return any(line.startswith(prefixes) for line in stderr.splitlines())


def confirm_launch(
    result: ExecResult, tools: Sequence[str], probe: Callable[[], ExecResult]
) -> ExecResult:
    """``result``, marked as a launch failure when the sandbox tool itself failed.

    A failed run with an error line from one of ``tools`` (bubblewrap, setpriv,
    unshare) is ambiguous, because the child may print such a line itself. ``probe``
    reruns the same sandbox setup with ``true`` as the child: only when that fails too
    is the result a launch failure. Successful, timed-out, and other failed runs are
    returned unchanged without a probe.
    """
    if result.exit_status == 0 or result.timed_out or result.launch_failed:
        return result
    if not tool_error(result.stderr, tools) or probe().exit_status == 0:
        return result
    return dataclasses.replace(result, launch_failed=True)


def checkouts(repo: Path) -> list[Path]:
    """``repo`` and, when it is a git worktree, the main checkout it belongs to.

    A worktree's ``.git`` is a file reading ``gitdir: <main>/.git/worktrees/<name>``.
    """
    out = [repo]
    marker = repo / ".git"
    if marker.is_file():
        text = marker.read_text(encoding="utf-8", errors="replace").strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                out.append(gitdir.parents[2])
    return out


def default_hidden(repo: Path | None = None) -> list[Path]:
    """Paths bwrap hides: the home directory and the repository's private/ directories.

    private/ holds unpublished findings and the E0 labels; sandboxed task code must
    never be able to read it, including when graderproof runs from a git worktree
    (such as the frozen E0 checkout) whose main checkout holds private/.
    ``repo`` defaults to the checkout this package was loaded from.
    """
    hidden = [Path.home()]
    root = Path(__file__).resolve().parents[2] if repo is None else repo
    for checkout in checkouts(root):
        if (checkout / "pyproject.toml").exists() and (checkout / "private").is_dir():
            hidden.append(checkout / "private")
    return hidden


def host_private_paths(
    keep: Sequence[Path],
    homes_root: Path = HOMES_ROOT,
    extras: Sequence[Path] = HOST_EXTRAS,
) -> list[Path]:
    """Host directories bwrap also hides (D48): every home directory and each extra.

    A candidate that is a kept path or one of its ancestors stays visible, so the working
    directory, bound paths, and the Python runtime remain reachable. Symbolic links and
    missing paths are skipped.
    """
    candidates = [p for p in extras if p.is_dir() and not p.is_symlink()]
    if homes_root.is_dir() and not homes_root.is_symlink():
        candidates += [p for p in homes_root.iterdir() if p.is_dir() and not p.is_symlink()]
    kept = [k.resolve() for k in keep]
    return sorted(
        {
            c
            for c in candidates
            if not any(k == c.resolve() or c.resolve() in k.parents for k in kept)
        }
    )


def uid_mapped(uid: int, uid_map: Path = Path("/proc/self/uid_map")) -> bool:
    """Whether ``uid`` is mapped in this process's user namespace (see user_namespaces(7)).

    Inside ``unshare -rn`` only one uid is mapped, so a child cannot switch to ``uid``.
    """
    try:
        lines = uid_map.read_text(encoding="ascii").splitlines()
    except OSError:
        return False
    for line in lines:
        parts = line.split()
        if len(parts) == 3 and all(x.isdigit() for x in parts):
            inside, _, count = (int(x) for x in parts)
            if inside <= uid < inside + count:
                return True
    return False


def give_to(path: Path, uid: int) -> None:
    """Make ``uid`` (and the group of the same number) own ``path`` and everything in it.

    Symbolic links are changed themselves and never followed.
    """
    os.lchown(path, uid, uid)
    for top, dirs, files in os.walk(path, followlinks=False):
        for name in [*dirs, *files]:
            os.lchown(os.path.join(top, name), uid, uid)


def mount_parents(binds: Sequence[Path], tmpfs_roots: Sequence[Path]) -> list[str]:
    """bwrap arguments that create, mode 0755, the parents of binds inside a tmpfs.

    bubblewrap creates a missing mount-point parent with the mode of its source, so a
    bind under a 0700 temporary directory would be unreachable for an unprivileged child
    (D48). Only directories strictly inside one of ``tmpfs_roots`` are created, so the
    host's permissions never change.
    """
    out: list[str] = []
    made: set[Path] = set()
    for b in binds:
        root = next((r for r in tmpfs_roots if r in b.parents), None)
        if root is None:
            continue
        for a in reversed(b.parents):
            if root in a.parents and a not in made:
                out += ["--perms", "0755", "--dir", str(a)]
                made.add(a)
    return out


class Sandbox(Protocol):
    """A way to run one command with a writable workspace and no network."""

    name: str
    isolates_writes: bool

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: Limits | None = None,
    ) -> ExecResult:
        """Run ``argv`` in ``cwd``; only ``writable`` paths may be written."""
        ...


@dataclass
class BwrapSandbox:
    """bubblewrap: read-only root, writable workspace binds, no network."""

    name: str = "bwrap"
    isolates_writes: bool = True
    hidden: Sequence[Path] = field(default_factory=default_hidden)
    hide_host: bool = True
    drop_privileges: bool = True

    def child_prefix(self) -> list[str]:
        """``setpriv`` arguments that make a root host's child unprivileged (D48), or none.

        The drop happens only when the effective uid is 0, ``setpriv`` exists, and
        :data:`NOBODY` is mapped in this user namespace; otherwise the child keeps the
        caller's uid, as before.
        """
        if not (self.drop_privileges and os.geteuid() == 0 and shutil.which("setpriv")):
            return []
        if not uid_mapped(NOBODY):
            return []
        return ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups", "--"]

    def command(
        self, argv: Sequence[str], cwd: Path, writable: Sequence[Path], readonly: Sequence[Path]
    ) -> list[str]:
        """The bwrap command line for ``argv``."""
        cmd = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
        cmd += ["--perms", "1777", "--tmpfs", "/tmp"]
        hidden = list(self.hidden)
        if self.hide_host:
            needed = [cwd, *writable, *readonly, *python_roots()]
            hidden += [h for h in host_private_paths(needed) if h not in hidden]
        roots = [Path("/tmp")]
        for h in hidden:
            if h.exists():
                cmd += ["--tmpfs", str(h)]
                roots.append(h)
        cmd += mount_parents([*python_roots(), *readonly, *writable], roots)
        for keep in python_roots():
            cmd += ["--ro-bind", str(keep), str(keep)]
        for r in readonly:
            cmd += ["--ro-bind", str(r), str(r)]
        for w in writable:
            cmd += ["--bind", str(w), str(w)]
        cmd += ["--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts"]
        cmd += ["--die-with-parent", "--new-session", "--chdir", str(cwd), "--"]
        return [*cmd, *self.child_prefix(), *argv]

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: Limits | None = None,
    ) -> ExecResult:
        """Run ``argv`` under bubblewrap; an unprivileged child is given the workspace."""
        lim = limits or Limits()
        cmd = self.command(argv, cwd, writable, readonly)
        if self.child_prefix():
            for w in writable:
                give_to(w, NOBODY)
        child_env = scrubbed_env(cwd, env)
        result = execute(cmd, child_env, lim, self.name)

        def probe() -> ExecResult:
            return execute(
                self.command(["true"], cwd, writable, readonly), child_env, lim, self.name
            )

        return confirm_launch(result, ("bwrap", "setpriv"), probe)


@dataclass
class UnshareSandbox:
    """User and network namespace via ``unshare -rn``: no network, no write isolation."""

    name: str = "unshare-netns"
    isolates_writes: bool = False

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: Limits | None = None,
    ) -> ExecResult:
        """Run ``argv`` in a fresh network namespace."""
        lim = limits or Limits()
        cmd = ["unshare", "-rn", "--", "sh", "-c", 'cd "$0" && exec "$@"', str(cwd), *argv]
        child_env = scrubbed_env(cwd, env)
        result = execute(cmd, child_env, lim, self.name)
        probe = ["unshare", "-rn", "--", "true"]
        return confirm_launch(
            result, ("unshare",), lambda: execute(probe, child_env, lim, self.name)
        )


@dataclass
class LocalSandbox:
    """No isolation beyond a scrubbed environment and limits (tests and own tasks only)."""

    name: str = "local"
    isolates_writes: bool = False

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: Limits | None = None,
    ) -> ExecResult:
        """Run ``argv`` in ``cwd`` directly."""
        lim = limits or Limits()
        cmd = ["sh", "-c", 'cd "$0" && exec "$@"', str(cwd), *argv]
        return execute(cmd, scrubbed_env(cwd, env), lim, self.name)


def python_roots() -> list[Path]:
    """Directories the current interpreter and virtualenv need, to keep them visible."""
    roots = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()}
    roots.add(Path(sys.executable).resolve().parent)
    roots.add(Path(__file__).resolve().parent.parent)  # the package source (editable installs)
    return sorted(roots)


def bwrap_works() -> bool:
    """Whether bubblewrap can create the namespaces it needs here."""
    if not shutil.which("bwrap"):
        return False
    probe = subprocess.run(
        ["bwrap", "--ro-bind", "/", "/", "--unshare-net", "--", "true"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


def unshare_works() -> bool:
    """Whether an unprivileged user and network namespace can be created."""
    if not shutil.which("unshare"):
        return False
    probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False)
    return probe.returncode == 0


def launch_problem(sandbox: Sandbox, limits: Limits | None = None) -> str:
    """Why ``sandbox`` cannot run a trivial command here; empty when it can.

    The probe runs ``true`` through the sandbox's own command line in a fresh temporary
    workspace, so it exercises the same mounts, namespaces, and privilege drop as a task.
    """
    ws = Path(tempfile.mkdtemp(prefix="gp-probe-"))
    try:
        res = sandbox.run(["true"], ws, [ws], limits=limits or Limits(timeout_s=30.0))
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    if res.exit_status == 0 and not res.timed_out:
        return ""
    if res.timed_out:
        return "timed out"
    lines = [line.strip() for line in res.stderr.splitlines() if line.strip()]
    return lines[-1] if lines else f"exit status {res.exit_status}"


def best_sandbox(require_write_isolation: bool = True) -> Sandbox | None:
    """The strongest sandbox that can run a command here (None if there is none).

    Without write isolation required, a network namespace is the fallback.
    """
    bwrap = BwrapSandbox()
    if bwrap_works() and not launch_problem(bwrap):
        return bwrap
    unshare = UnshareSandbox()
    if not require_write_isolation and unshare_works() and not launch_problem(unshare):
        return unshare
    return None
