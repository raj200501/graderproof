"""Tests for graderproof.sandbox."""

from __future__ import annotations

import os
import shutil
import tempfile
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
    quick = sb.LocalSandbox().run(
        ["sh", "-c", "printf 0123456789abcdef"], tmp_path, [tmp_path], limits=lim
    )
    assert quick.stdout.startswith("0123456789")
    assert "truncated" in quick.stdout


def test_missing_program_is_reported(tmp_path: Path) -> None:
    res = sb.execute(["/nonexistent/program"], {}, sb.Limits(), "test")
    assert res.exit_status == 127
    assert "could not start" in res.stderr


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


def test_docker_command_shape(tmp_path: Path) -> None:
    cmd = sb.DockerSandbox(image="img:1").command(
        ["true"], tmp_path, [tmp_path], sb.Limits(memory_mb=64)
    )
    assert cmd[:6] == ["docker", "run", "--rm", "--network", "none", "--memory"]
    assert "img:1" in cmd and cmd[-1] == "true"
    assert f"{tmp_path}:{tmp_path}" in cmd


def test_docker_run_without_daemon_fails_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sb,
        "execute",
        lambda cmd, env, lim, backend: sb.ExecResult(1, "", cmd[0], 0.0, False, backend),
    )
    res = sb.DockerSandbox(image="img").run(["true"], tmp_path, [tmp_path])
    assert res.stderr == "docker"
    assert res.backend == "docker"


def test_python_roots_include_package_source() -> None:
    roots = sb.python_roots()
    assert any((r / "graderproof").is_dir() for r in roots)


def test_best_sandbox_preference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "bwrap_works", lambda: True)
    assert isinstance(sb.best_sandbox(), sb.BwrapSandbox)
    monkeypatch.setattr(sb, "bwrap_works", lambda: False)
    monkeypatch.setattr(sb, "unshare_works", lambda: True)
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
