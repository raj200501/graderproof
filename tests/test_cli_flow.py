"""End-to-end CLI flow: an offline audit from recorded answers, then repair.

The audit covers the demo task word-stats, whose recorded model answers are in
examples/demo/model_store (ingested in the project ledger), so it runs with model calls
disabled and needs no network or model.
"""

from __future__ import annotations

import io
import json
from collections.abc import Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import pytest

from graderproof import sandbox as sb
from graderproof.cli import main

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"


@dataclass(frozen=True)
class Audited:
    """What one CLI audit run returned and where it wrote."""

    status: int
    stdout: str
    stderr: str
    bench: Path
    out: Path


@pytest.fixture(scope="module")
def audited(tmp_path_factory: pytest.TempPathFactory) -> Audited:
    base = tmp_path_factory.mktemp("flow")
    bench = base / "demo"  # the directory name is the benchmark name the answers were made for
    bench.mkdir()
    (bench / "word-stats").symlink_to(DEMO / "word-stats")
    out = base / "audit"
    argv = ["audit", str(bench), "--sandbox", "local", "--out", str(out)]
    argv += ["--cache", str(base / "cache"), "--review-queue", str(base / "queue")]
    argv += ["--store", str(DEMO / "model_store")]
    argv += ["--ledger", str(ROOT / "artifacts" / "usage" / "ledger.jsonl")]
    argv += ["--budget", str(ROOT / "budget.toml"), "--replicates", "200"]
    stdout, stderr = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("GRADERPROOF_NO_MODEL_CALLS", "1")
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(argv)
    return Audited(status, stdout.getvalue(), stderr.getvalue(), bench, out)


def test_an_offline_audit_ends_with_a_readable_summary(audited: Audited) -> None:
    assert audited.status == 0, audited.stderr
    aggregate = json.loads(audited.stdout)
    assert aggregate["n_tasks"] == 1 and aggregate["n_scorable"] == 1
    lines = audited.stderr.splitlines()
    assert lines[0] == (
        "graderproof audit: sandbox local: no isolation (only for tasks you wrote yourself)"
    )
    text = "\n".join(lines[1:])
    assert "graderproof audit: 1 task audited, 1 scorable" in text
    assert "with a false accept: 1 of 1 scorable; with a false reject: 0 of 1" in text
    evidence = sorted((audited.out / "evidence").glob("*.json"))
    assert len(evidence) == 1
    assert f"false accept: demo:word-stats ({evidence[0]})" in text
    for name in ("tasks.jsonl", "variants.jsonl", "summary.json"):
        assert str(audited.out / name) in text and (audited.out / name).exists()
    assert f"evidence: {audited.out / 'evidence'}" in text


def repair_args(audited: Audited, tmp_path: Path, *extra: str) -> list[str]:
    budget = tmp_path / "b.toml"
    budget.write_text((ROOT / "budget.toml").read_text())
    argv = ["repair", str(audited.bench), "--evidence", str(audited.out / "evidence")]
    argv += ["--out", str(tmp_path / "e4"), "--benchmark", "demo", "--k", "1"]
    argv += ["--store", str(tmp_path / "s"), "--ledger", str(tmp_path / "l.jsonl")]
    argv += ["--budget", str(budget), "--cache", str(tmp_path / "c")]
    return [*argv, *extra]


def test_repair_writes_patches_under_out_and_says_where(
    audited: Audited, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(repair_args(audited, tmp_path, "--sandbox", "local")) == 0
    captured = capsys.readouterr()
    patch = tmp_path / "e4" / "patches" / "word-stats.patch"
    log = tmp_path / "e4" / "patches" / "word-stats.validation.json"
    assert patch.exists() and log.exists()
    summary = json.loads((tmp_path / "e4" / "summary.json").read_text())
    assert [r["patch"] for r in summary["repaired"]] == [patch.as_posix()]
    err = captured.err
    assert err.splitlines()[0].startswith("graderproof repair: sandbox local: no isolation")
    assert f"patch: {patch}" in err and f"validation log: {log}" in err
    assert f"summary: {tmp_path / 'e4' / 'summary.json'}" in err
    assert json.loads(captured.out) == {"repaired": 1, "unrepaired": 0, "with_survivors": 1}
    assert not Path("outbound/patches/demo").exists()


def test_repair_publishes_only_with_publish_dir(
    audited: Audited, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    publish = tmp_path / "pub"
    argv = repair_args(audited, tmp_path, "--sandbox", "local", "--publish-dir", str(publish))
    assert main(argv) == 0
    assert (publish / "demo" / "word-stats.patch").exists()
    assert not (tmp_path / "e4" / "patches").exists()
    assert f"patch: {publish / 'demo' / 'word-stats.patch'}" in capsys.readouterr().err


def test_repair_refuses_a_sandbox_that_cannot_run(
    audited: Audited,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original = sb.BwrapSandbox.command

    def command(
        self: sb.BwrapSandbox,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path],
    ) -> list[str]:
        return ["/nonexistent/bwrap", *original(self, argv, cwd, writable, readonly)[1:]]

    monkeypatch.setattr(sb.BwrapSandbox, "command", command)
    assert main(repair_args(audited, tmp_path, "--sandbox", "bwrap")) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "--sandbox bwrap" in err and "could not start /nonexistent/bwrap" in err
    assert main(repair_args(audited, tmp_path)) == 1  # auto: no write isolation here now
    assert "--allow-unisolated" in capsys.readouterr().err
    assert not (tmp_path / "e4").exists()


def test_repair_stops_on_a_launch_failure(
    audited: Audited,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never_starts(
        self: object,
        argv: Sequence[str],
        cwd: Path,
        writable: Sequence[Path],
        readonly: Sequence[Path] = (),
        env: Mapping[str, str] | None = None,
        limits: sb.Limits | None = None,
    ) -> sb.ExecResult:
        err = f"could not start {argv[0]}: [Errno 2] No such file or directory"
        return sb.ExecResult(127, "", err, 0.0, False, "local", launch_failed=True)

    monkeypatch.setattr(sb.LocalSandbox, "run", never_starts)
    assert main(repair_args(audited, tmp_path, "--sandbox", "local")) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "demo:word-stats" in err.strip().splitlines()[-1]
    assert "could not start" in err
    assert not (tmp_path / "e4" / "summary.json").exists()


def test_repair_needs_evidence_for_the_target(
    audited: Audited, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = repair_args(audited, tmp_path, "--sandbox", "local")
    argv[argv.index("--evidence") + 1] = str(tmp_path / "nowhere")
    assert main(argv) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1
    assert "no evidence" in err and str(tmp_path / "nowhere") in err


def test_repair_rejects_unreadable_evidence(
    audited: Audited, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad-evidence"
    bad.mkdir()
    (bad / "broken.json").write_text("{not json")
    argv = repair_args(audited, tmp_path, "--sandbox", "local")
    argv[argv.index("--evidence") + 1] = str(bad)
    assert main(argv) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "Traceback" not in err
    assert f"{bad / 'broken.json'}: not valid JSON" in err
