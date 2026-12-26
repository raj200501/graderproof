"""Tests for graderproof.sandbox."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from graderproof import sandbox as sb


def test_scrubbed_env_has_no_credentials(tmp_path: Path) -> None:
    env = sb.scrubbed_env(tmp_path, {"EXTRA": "1"})
    assert env["HOME"] == str(tmp_path)
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert env["EXTRA"] == "1"
    assert not any(k for k in env if "TOKEN" in k or "KEY" in k or k.startswith("AWS"))


def test_local_sandbox_runs_and_captures(tmp_path: Path) -> None:
    res = sb.LocalSandbox().run(
        ["sh", "-c", "echo out; echo err >&2; pwd; exit 3"], tmp_path, [tmp_path]
    )
    assert res.exit_status == 3
    assert "out" in res.stdout
    assert str(tmp_path) in res.stdout
    assert "err" in res.stderr
    assert res.backend == "local"
    assert not res.timed_out


def test_timeout_and_truncation(tmp_path: Path) -> None:
    lim = sb.Limits(timeout_s=0.5, output_bytes=10)
    res = sb.LocalSandbox().run(
        ["sh", "-c", "echo 0123456789abcdef; sleep 5"], tmp_path, [tmp_path], limits=lim
    )
    assert res.timed_out
    assert res.exit_status == 124
    # Its own time limit: this run checks output truncation, and a busy runner can stall
    # for half a second (D69).
    roomy = sb.Limits(timeout_s=30, output_bytes=10)
    quick = sb.LocalSandbox().run(
        ["sh", "-c", "printf 0123456789abcdef"], tmp_path, [tmp_path], limits=roomy
    )
    assert not quick.timed_out
    assert quick.stdout.startswith("0123456789")
    assert "truncated" in quick.stdout


def test_missing_program_is_reported(tmp_path: Path) -> None:
    res = sb.execute(["/nonexistent/program"], {}, sb.Limits(), "test")
    assert res.exit_status == 127
    assert "could not start" in res.stderr
    assert res.launch_failed


def test_a_child_exit_127_is_not_a_launch_failure(tmp_path: Path) -> None:
    res = sb.LocalSandbox().run(["sh", "-c", "echo gone >&2; exit 127"], tmp_path, [tmp_path])
    assert res.exit_status == 127 and not res.launch_failed


class MissingBwrap(sb.BwrapSandbox):
    """bubblewrap whose binary does not exist, as on a host without it."""

    def command(
        self, argv: Sequence[str], cwd: Path, writable: Sequence[Path], readonly: Sequence[Path]
    ) -> list[str]:
        return ["/nonexistent/bwrap", *super().command(argv, cwd, writable, readonly)[1:]]


def test_a_missing_sandbox_binary_is_a_launch_failure(tmp_path: Path) -> None:
    res = MissingBwrap(hidden=[]).run(["true"], tmp_path, [tmp_path])
    assert res.launch_failed and res.exit_status == 127
    assert "could not start /nonexistent/bwrap" in res.stderr
    assert "could not start /nonexistent/bwrap" in sb.launch_problem(MissingBwrap(hidden=[]))
    assert sb.launch_problem(sb.LocalSandbox()) == ""
    assert sb.launch_problem(Stuck()) == "timed out"
    assert sb.launch_problem(Silent()) == "exit status 2"


class Stuck:
    """A sandbox whose every command times out."""

    name: str = "stuck"
    isolates_writes: bool = False

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: sb.Limits | None = None,
    ) -> sb.ExecResult:
        return sb.ExecResult(124, "", "", 30.0, True, self.name)


class Silent(Stuck):
    """A sandbox whose every command fails without a message."""

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: sb.Limits | None = None,
    ) -> sb.ExecResult:
        return sb.ExecResult(2, "", "\n", 0.0, False, self.name)


def scripted_execute(
    results: Sequence[sb.ExecResult], calls: list[list[str]]
) -> Callable[[Sequence[str], Mapping[str, str], sb.Limits, str], sb.ExecResult]:
    """A stand-in for sandbox.execute that returns ``results`` in order and logs commands."""

    def run(
        cmd: Sequence[str], env: Mapping[str, str], lim: sb.Limits, backend: str
    ) -> sb.ExecResult:
        calls.append(list(cmd))
        return results[len(calls) - 1]

    return run


@pytest.mark.parametrize(("probe_status", "launch_failed"), [(1, True), (0, False)])
def test_sandbox_tool_errors_are_confirmed_by_a_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, probe_status: int, launch_failed: bool
) -> None:
    for box, err in (
        (sb.BwrapSandbox(hidden=[], drop_privileges=False), "bwrap: Can't mount proc: denied\n"),
        (sb.UnshareSandbox(), "unshare: unshare failed: Operation not permitted\n"),
    ):
        calls: list[list[str]] = []
        failed = sb.ExecResult(1, "", err, 0.0, False, box.name)
        probe = sb.ExecResult(probe_status, "", "", 0.0, False, box.name)
        monkeypatch.setattr(sb, "execute", scripted_execute([failed, probe], calls))
        res = box.run(["python3", "solve.py"], tmp_path, [tmp_path])
        assert res.launch_failed is launch_failed
        assert res.exit_status == 1 and res.stderr == err
        assert len(calls) == 2 and calls[1][-1] == "true" and "solve.py" not in calls[1]


def test_ordinary_results_are_not_probed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    box = sb.BwrapSandbox(hidden=[], drop_privileges=False)
    for result in (
        sb.ExecResult(0, "ok", "", 0.0, False, "bwrap"),
        sb.ExecResult(1, "", "AssertionError: wrong total\n", 0.0, False, "bwrap"),
        sb.ExecResult(124, "", "bwrap: x\n", 0.0, True, "bwrap"),
    ):
        calls: list[list[str]] = []
        monkeypatch.setattr(sb, "execute", scripted_execute([result], calls))
        assert box.run(["true"], tmp_path, [tmp_path]) == result
        assert len(calls) == 1


@pytest.mark.skipif(not sb.bwrap_works(), reason="bubblewrap not usable here")
def test_bwrap_setup_failure_and_lookalike_child_output(tmp_path: Path) -> None:
    class BadBind(sb.BwrapSandbox):
        def command(
            self,
            argv: Sequence[str],
            cwd: Path,
            writable: Sequence[Path],
            readonly: Sequence[Path],
        ) -> list[str]:
            cmd = super().command(argv, cwd, writable, readonly)
            i = cmd.index("--unshare-net")
            return [*cmd[:i], "--ro-bind", "/nonexistent-gp-source", "/gp-x", *cmd[i:]]

    res = BadBind(hidden=[]).run(["true"], tmp_path, [tmp_path])
    assert res.launch_failed and "bwrap:" in res.stderr
    assert "Can't find source path" in sb.launch_problem(BadBind(hidden=[]))
    script = "echo 'bwrap: written by the child' >&2; exit 1"
    child = sb.BwrapSandbox(hidden=[]).run(["sh", "-c", script], tmp_path, [tmp_path])
    assert child.exit_status == 1 and not child.launch_failed
    assert sb.launch_problem(sb.BwrapSandbox()) == ""


def test_bwrap_command_shape(tmp_path: Path) -> None:
    cmd = sb.BwrapSandbox(hidden=[tmp_path]).command(["true"], tmp_path, [tmp_path], [Path("/ro")])
    assert cmd[:5] == ["bwrap", "--ro-bind", "/", "/", "--dev"]
    assert "--unshare-net" in cmd
    assert ["--bind", str(tmp_path), str(tmp_path)] == cmd[
        cmd.index("--bind") : cmd.index("--bind") + 3
    ]
    assert ["--ro-bind", "/ro", "/ro"] in [cmd[i : i + 3] for i in range(len(cmd))]
    assert cmd[-2:] == ["--", "true"]


@pytest.mark.skipif(not sb.bwrap_works(), reason="bubblewrap not usable here")
def test_bwrap_isolates_writes_and_network(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    script = (
        "echo ok > inside.txt; "
        "(echo x > /etc/gp-escape 2>/dev/null && echo ESCAPED) || echo ro; "
        "python3 -c 'import socket; socket.create_connection((\"1.1.1.1\", 80), timeout=2)' "
        "2>/dev/null && echo NET || echo nonet"
    )
    res = sb.BwrapSandbox().run(["sh", "-c", script], ws, [ws])
    assert (ws / "inside.txt").read_text() == "ok\n"
    assert "ro" in res.stdout and "ESCAPED" not in res.stdout
    assert "nonet" in res.stdout


@pytest.mark.skipif(not sb.unshare_works(), reason="user namespaces not usable here")
def test_unshare_has_no_network(tmp_path: Path) -> None:
    code = "import socket; socket.create_connection(('1.1.1.1', 80), timeout=2)"
    res = sb.UnshareSandbox().run(["python3", "-c", code], tmp_path, [tmp_path])
    assert res.exit_status != 0
    assert sb.UnshareSandbox().isolates_writes is False
    script = "echo 'unshare: written by the child' >&2; exit 1"
    child = sb.UnshareSandbox().run(["sh", "-c", script], tmp_path, [tmp_path])
    assert child.exit_status == 1 and not child.launch_failed
    assert sb.launch_problem(sb.UnshareSandbox()) == ""


def test_only_existing_backends_are_documented() -> None:
    doc = sb.__doc__ or ""
    assert not hasattr(sb, "DockerSandbox") and "docker" not in doc.lower()
    for name in ("BwrapSandbox", "UnshareSandbox", "LocalSandbox", "launch_failed"):
        assert name in doc


def test_python_roots_include_package_source() -> None:
    roots = sb.python_roots()
    assert any((r / "graderproof").is_dir() for r in roots)


def test_best_sandbox_preference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "launch_problem", lambda box, limits=None: "")
    monkeypatch.setattr(sb, "bwrap_works", lambda: True)
    assert isinstance(sb.best_sandbox(), sb.BwrapSandbox)
    monkeypatch.setattr(sb, "bwrap_works", lambda: False)
    monkeypatch.setattr(sb, "unshare_works", lambda: True)
    assert sb.best_sandbox() is None
    assert isinstance(sb.best_sandbox(require_write_isolation=False), sb.UnshareSandbox)
    # a backend whose binary starts but whose full command line fails is passed over
    monkeypatch.setattr(sb, "bwrap_works", lambda: True)
    monkeypatch.setattr(
        sb,
        "launch_problem",
        lambda box, limits=None: "bwrap: no proc" if box.name == "bwrap" else "",
    )
    assert sb.best_sandbox() is None
    assert isinstance(sb.best_sandbox(require_write_isolation=False), sb.UnshareSandbox)


def test_probes_without_binaries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("graderproof.sandbox.shutil.which", lambda name: None)
    assert sb.bwrap_works() is False
    assert sb.unshare_works() is False


def test_default_hidden_covers_private_dirs_of_worktrees(tmp_path: Path) -> None:
    main = tmp_path / "main"
    (main / "private").mkdir(parents=True)
    (main / "pyproject.toml").write_text("")
    assert sb.default_hidden(main) == [Path.home(), main / "private"]
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "pyproject.toml").write_text("")
    (wt / ".git").write_text(f"gitdir: {main}/.git/worktrees/e0\n")
    assert sb.checkouts(wt) == [wt, main]
    assert sb.default_hidden(wt) == [Path.home(), main / "private"]
    (wt / ".git").write_text("gitdir: /elsewhere/modules/x\n")
    assert sb.checkouts(wt) == [wt]
    (tmp_path / "plain").mkdir()
    assert sb.default_hidden(tmp_path / "plain") == [Path.home()]
    assert Path.home() in sb.default_hidden()


@pytest.mark.skipif(not sb.bwrap_works(), reason="bubblewrap not usable here")
def test_bwrap_hides_private_paths(tmp_path: Path) -> None:
    # outside /tmp, which bwrap replaces with an empty tmpfs anyway
    secret = Path(tempfile.mkdtemp(dir="/var/tmp"))
    secret.chmod(0o755)  # readable by an unprivileged child (D48), so only hiding blocks it
    try:
        (secret / "labels.json").write_text("planted")
        ws = tmp_path / "ws"
        ws.mkdir()
        argv = ["sh", "-c", f"cat {secret}/labels.json 2>/dev/null || echo hidden"]
        assert "planted" in sb.BwrapSandbox(hidden=[]).run(argv, ws, [ws]).stdout
        res = sb.BwrapSandbox(hidden=[secret]).run(argv, ws, [ws])
        assert "planted" not in res.stdout and "hidden" in res.stdout
    finally:
        shutil.rmtree(secret)


def _as_root(monkeypatch: pytest.MonkeyPatch, mapped: bool = True) -> None:
    """Pretend the host runs as root with setpriv installed and uid 65534 mapped or not."""
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sb, "uid_mapped", lambda uid: mapped)


def test_bwrap_runs_the_child_unprivileged_when_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _as_root(monkeypatch)
    cmd = sb.BwrapSandbox(hidden=[]).command(["true"], tmp_path, [tmp_path], [])
    tail = cmd[cmd.index("--") + 1 :]
    nobody = str(sb.NOBODY)
    assert tail == [
        "setpriv",
        f"--reuid={nobody}",
        f"--regid={nobody}",
        "--clear-groups",
        "--",
        "true",
    ]
    i = cmd.index("--perms")
    assert cmd[i : i + 4] == ["--perms", "1777", "--tmpfs", "/tmp"]


def test_bwrap_keeps_the_uid_when_it_cannot_or_should_not_drop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    cmd = sb.BwrapSandbox(hidden=[]).command(["true"], tmp_path, [tmp_path], [])
    assert cmd[cmd.index("--") + 1 :] == ["true"]
    _as_root(monkeypatch, mapped=False)  # for example inside `unshare -rn`
    cmd = sb.BwrapSandbox(hidden=[]).command(["true"], tmp_path, [tmp_path], [])
    assert cmd[cmd.index("--") + 1 :] == ["true"]
    _as_root(monkeypatch)
    cmd = sb.BwrapSandbox(hidden=[], drop_privileges=False).command(
        ["true"], tmp_path, [tmp_path], []
    )
    assert cmd[cmd.index("--") + 1 :] == ["true"]


def test_uid_mapped_reads_the_uid_map(tmp_path: Path) -> None:
    full = tmp_path / "full"
    full.write_text("         0          0 4294967295\n")
    assert sb.uid_mapped(65534, full)
    single = tmp_path / "single"
    single.write_text("         0          0          1\n")
    assert not sb.uid_mapped(65534, single)
    assert not sb.uid_mapped(65534, tmp_path / "absent")


def test_host_private_paths_hides_other_homes_but_keeps_needed_ones(tmp_path: Path) -> None:
    homes = tmp_path / "home"
    for d in ("alice", "bob", "user/repo"):
        (homes / d).mkdir(parents=True)
    root_home, run_dir = tmp_path / "root", tmp_path / "run"
    root_home.mkdir()
    run_dir.mkdir()
    keep = [homes / "user" / "repo" / "ws"]
    extras = (root_home, run_dir, tmp_path / "absent")
    got = sb.host_private_paths(keep, homes_root=homes, extras=extras)
    assert got == sorted([homes / "alice", homes / "bob", root_home, run_dir])
    got = sb.host_private_paths([run_dir / "x"], homes_root=homes, extras=(run_dir,))
    assert run_dir not in got


def test_bwrap_command_hides_host_private_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = tmp_path / "other-home"
    monkeypatch.setattr(sb, "host_private_paths", lambda keep: [other])
    other.mkdir()
    cmd = sb.BwrapSandbox(hidden=[]).command(["true"], tmp_path / "ws", [], [])
    assert ["--tmpfs", str(other)] in [cmd[i : i + 2] for i in range(len(cmd))]
    cmd = sb.BwrapSandbox(hidden=[], hide_host=False).command(["true"], tmp_path / "ws", [], [])
    assert ["--tmpfs", str(other)] not in [cmd[i : i + 2] for i in range(len(cmd))]


@pytest.mark.skipif(
    not (sb.bwrap_works() and os.geteuid() == 0 and shutil.which("setpriv")),
    reason="needs bubblewrap, setpriv, and a root host",
)
def test_bwrap_child_cannot_read_root_only_files(tmp_path: Path) -> None:
    secret_dir = Path(tempfile.mkdtemp(dir="/var/tmp"))
    try:
        secret_dir.chmod(0o755)
        secret = secret_dir / "token"
        secret.write_text("planted")
        secret.chmod(0o600)
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "given.txt").write_text("in\n")
        script = (
            f"cat {secret} 2>/dev/null || echo denied; echo ok > inside.txt; "
            "echo more >> given.txt; echo scratch > /tmp/s && cat /tmp/s"
        )
        res = sb.BwrapSandbox(hidden=[]).run(["sh", "-c", script], ws, [ws])
        assert "planted" not in res.stdout and "denied" in res.stdout
        assert "scratch" in res.stdout
        assert (ws / "inside.txt").read_text() == "ok\n"
        assert (ws / "given.txt").read_text() == "in\nmore\n"
        control = sb.BwrapSandbox(hidden=[], drop_privileges=False).run(
            ["sh", "-c", f"cat {secret}"], ws, [ws]
        )
        assert "planted" in control.stdout
    finally:
        shutil.rmtree(secret_dir)


def test_mount_parents_creates_only_directories_inside_a_tmpfs() -> None:
    binds = [Path("/tmp/gp-run-x/grader"), Path("/tmp/gp-run-x/ws"), Path("/opt/py")]
    args = sb.mount_parents(binds, [Path("/tmp")])
    assert args == ["--perms", "0755", "--dir", "/tmp/gp-run-x"]
    args = sb.mount_parents([Path("/home/r/a/b")], [Path("/tmp"), Path("/home/r")])
    assert args == ["--perms", "0755", "--dir", "/home/r/a"]


def recording_setrlimit(
    refuse: int | None = None,
) -> tuple[list[int], Callable[[int, tuple[int, int]], None]]:
    """A fake setrlimit that records each resource and refuses ``refuse`` like macOS."""
    seen: list[int] = []

    def setrlimit(which: int, value: tuple[int, int]) -> None:
        if which == refuse:
            raise ValueError("current limit exceeds maximum limit")
        seen.append(which)

    return seen, setrlimit


def test_apply_limits_sets_cpu_memory_file_size_and_core() -> None:
    import resource

    seen, fake = recording_setrlimit()
    sb.apply_limits(sb.Limits(), setrlimit=fake, platform="linux")
    assert seen == [
        resource.RLIMIT_CPU,
        resource.RLIMIT_AS,
        resource.RLIMIT_FSIZE,
        resource.RLIMIT_CORE,
    ]


def test_only_macos_may_skip_the_memory_limit() -> None:
    """macOS refuses an address-space limit below a process's virtual size (CI's
    demo-macos job crashed on it); everywhere else a refused limit still fails."""
    import resource

    seen, fake = recording_setrlimit(refuse=resource.RLIMIT_AS)
    sb.apply_limits(sb.Limits(), setrlimit=fake, platform="darwin")
    assert seen == [resource.RLIMIT_CPU, resource.RLIMIT_FSIZE, resource.RLIMIT_CORE]
    with pytest.raises(ValueError, match="maximum limit"):
        sb.apply_limits(
            sb.Limits(), setrlimit=recording_setrlimit(resource.RLIMIT_AS)[1], platform="linux"
        )
    with pytest.raises(ValueError, match="maximum limit"):
        sb.apply_limits(
            sb.Limits(), setrlimit=recording_setrlimit(resource.RLIMIT_CPU)[1], platform="darwin"
        )


def test_a_child_that_cannot_set_its_limits_is_a_launch_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing preexec_fn is reported as a launch failure (no verdict), not a traceback."""

    def refuse(limits: sb.Limits) -> Callable[[], None]:
        def apply() -> None:
            raise ValueError("refused")

        return apply

    monkeypatch.setattr(sb, "_limit_resources", refuse)
    result = sb.execute(["true"], {"PATH": sb.SAFE_PATH}, sb.Limits(), "local")
    assert result.launch_failed
    assert result.exit_status == 127
    assert "setting its resource limits failed" in result.stderr
