"""The E1 round scripts find the repository from where they are, not from /home/user (CQ-17).

Each test copies a script into a fresh git repository and runs it from another
directory. A fake ``uv`` (for tools/e1_round.sh) or a stub transcript_audit.py (for
tools/e1_worker_audit.sh) records what it was given, so no audit runs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ("e1_round.sh", "e1_worker_audit.sh")
#: The one absolute path the round passes that is not under the repository.
SYSTEM_PYTHON = "/usr/bin/python3.12"


def clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GRADERPROOF_"))}
    env.update(extra)
    return env


def checkout(root: Path, script: str, *, git: bool = True) -> Path:
    """A directory holding ``tools/<script>``, made a git repository if ``git``."""
    repo = root / "repo"
    (repo / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "tools" / script, repo / "tools" / script)
    if git:
        subprocess.run(["git", "init", "-q", str(repo)], check=True, env=clean_env())
    return repo.resolve()


def run(
    repo: Path, script: str, args: list[str], cwd: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    cmd = ["bash", str(repo / "tools" / script), *args]
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False)


def fake_uv(root: Path, exit_status: int) -> tuple[dict[str, str], Path]:
    """Environment that puts a recording ``uv`` first on PATH, and the file it writes."""
    bindir, record = root / "bin", root / "uv-calls.jsonl"
    bindir.mkdir()
    uv = bindir / "uv"
    uv.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"with open({str(record)!r}, 'a') as f:\n"
        "    f.write(json.dumps({'cwd': os.getcwd(), 'args': sys.argv[1:]}) + '\\n')\n"
        "print('fake audit output')\n"
        f"sys.exit({exit_status})\n"
    )
    uv.chmod(0o755)
    return clean_env(PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}"), record


def values(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == flag]


def absolute_paths(args: list[str]) -> Iterator[str]:
    for arg in args:
        value = arg.split("=", 1)[1] if "=" in arg else arg
        if value.startswith("/"):
            yield value


@pytest.mark.parametrize("script", SCRIPTS)
def test_scripts_name_no_home_directory(script: str) -> None:
    assert "/home/" not in (ROOT / "tools" / script).read_text(encoding="utf-8")


@pytest.mark.parametrize("bench", ["tau2", "bfcl", "humaneval"])
def test_round_runs_in_the_worktree_beside_the_repository(tmp_path: Path, bench: str) -> None:
    repo = checkout(tmp_path, "e1_round.sh")
    worktree = Path(f"{repo}-e1-0003")
    worktree.mkdir()
    env, record = fake_uv(tmp_path, exit_status=3)
    proc = run(repo, "e1_round.sh", [bench, "r9"], cwd=tmp_path, env=env)
    assert proc.returncode == 3, proc.stderr  # the audit's own status (3: paused)
    assert proc.stdout.splitlines()[-2:] == ["fake audit output", "exit 3"]
    (call,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert Path(call["cwd"]) == worktree
    args = call["args"]
    assert args[:5] == ["run", "--frozen", "graderproof", "audit", f"runs/e1/{bench}"]
    assert values(args, "--ledger") == [f"{repo}/artifacts/usage/ledger.jsonl"]
    assert values(args, "--review-queue") == [f"{repo}/private/review_queue"]
    assert values(args, "--cache") == [f"{repo}/runs/cache-{bench}-0003"]
    assert values(args, "--evidence") == [f"{repo}/private/evidence/{bench}-0003"]
    outside = [p for p in absolute_paths(args) if not p.startswith(f"{repo}/")]
    assert outside == ([SYSTEM_PYTHON] if bench == "bfcl" else [])
    log = repo / "runs" / f"e1-0003-{bench}-r9.log"
    assert log.read_text() == "fake audit output\nexit 3\n"


def test_round_environment_overrides_still_win(tmp_path: Path) -> None:
    repo = checkout(tmp_path, "e1_round.sh")
    main, frozen = tmp_path / "main", tmp_path / "frozen"
    frozen.mkdir()
    env, record = fake_uv(tmp_path, exit_status=0)
    env.update(GRADERPROOF_MAIN=str(main), GRADERPROOF_E1_WORKTREE=str(frozen))
    assert run(repo, "e1_round.sh", ["tau2", "r1"], cwd=tmp_path, env=env).returncode == 0
    (call,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert Path(call["cwd"]) == frozen
    assert values(call["args"], "--ledger") == [f"{main}/artifacts/usage/ledger.jsonl"]
    assert (main / "runs" / "e1-0003-tau2-r1.log").is_file()
    assert not (repo / "runs").exists()


def test_round_worktree_follows_an_overridden_main_checkout(tmp_path: Path) -> None:
    repo = checkout(tmp_path, "e1_round.sh")
    main = tmp_path / "main"
    Path(f"{main}-e1-0003").mkdir(parents=True)
    env, record = fake_uv(tmp_path, exit_status=0)
    env.update(GRADERPROOF_MAIN=str(main))
    assert run(repo, "e1_round.sh", ["bfcl", "r1"], cwd=tmp_path, env=env).returncode == 0
    (call,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert Path(call["cwd"]) == Path(f"{main}-e1-0003")


STUB_AUDIT = """import json, sys
print(json.dumps({"clean": True, "outside_allowed": [], "transcript": sys.argv[-1],
                  "argv": sys.argv[1:]}))
"""


def test_worker_audit_allows_paths_in_the_repository(tmp_path: Path) -> None:
    repo = checkout(tmp_path, "e1_worker_audit.sh")
    (repo / "tools" / "transcript_audit.py").write_text(STUB_AUDIT)
    transcripts, tsv, out = tmp_path / "transcripts", tmp_path / "w.tsv", tmp_path / "o.jsonl"
    transcripts.mkdir()
    tsv.write_text("a1\th1\ttau2-0003\n")
    env = clean_env(GRADERPROOF_TRANSCRIPTS=str(transcripts))
    proc = run(repo, "e1_worker_audit.sh", [str(tsv), str(out)], cwd=tmp_path, env=env)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "1 transcripts audited; 0 touched other paths"
    (row,) = [json.loads(line) for line in out.read_text().splitlines()]
    store = f"{repo}/private/model_calls/tau2-0003"
    assert row["argv"] == [
        "--repo",
        str(repo),
        "--allow",
        f"{store}/requests/h1.json",
        "--allow",
        f"{store}/responses/h1.json",
        f"{transcripts}/agent-a1.jsonl",
    ]
    assert (row["request"], row["benchmark"], "transcript" in row) == ("h1", "tau2-0003", False)


@pytest.mark.parametrize("script", SCRIPTS)
def test_outside_a_repository_the_scripts_stop(tmp_path: Path, script: str) -> None:
    repo = checkout(tmp_path, script, git=False)
    out = tmp_path / "o.jsonl"
    args = ["tau2", "r1"] if script == "e1_round.sh" else [str(tmp_path / "w.tsv"), str(out)]
    env = clean_env(GIT_CEILING_DIRECTORIES=str(tmp_path), GRADERPROOF_TRANSCRIPTS=str(tmp_path))
    proc = run(repo, script, args, cwd=tmp_path, env=env)
    assert proc.returncode == 2
    assert f"{script}: not in a git repository; set GRADERPROOF_MAIN" in proc.stderr
    assert not out.exists() and not (repo / "runs").exists()
