"""Tests for graderproof.cli."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from graderproof import __version__
from graderproof import sandbox as sb
from graderproof.cli import (
    COMMANDS,
    HANDLERS,
    PENDING,
    audit_report,
    build_parser,
    confirmatory_refusal,
    main,
    parse_env,
    parse_substitute,
    repair_report,
    sample_check,
    task_refusal,
    user_error,
)
from graderproof.run import SandboxPolicyError

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "graderproof" in capsys.readouterr().out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_describes_the_tool_and_its_exit_statuses() -> None:
    text = build_parser().format_help()
    assert "false accept" in text and "``" not in text
    for status in ("0 ", "1 ", "2 ", "3 "):
        assert f"  {status}" in text


def test_parser_lists_every_command() -> None:
    help_text = build_parser().format_help()
    for command in COMMANDS:
        assert command in help_text


@pytest.mark.parametrize("command", ["report", "card"])
def test_unbuilt_placeholders_are_gone(command: str) -> None:
    assert command not in COMMANDS
    assert set(COMMANDS) == set(HANDLERS)
    with pytest.raises(SystemExit) as exc:
        main([command, "x"])
    assert exc.value.code == 2


def subparser(name: str) -> argparse.ArgumentParser:
    sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    parser = sub.choices[name]
    assert isinstance(parser, argparse.ArgumentParser)
    return parser


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_every_option_has_help(command: str) -> None:
    missing = [a.dest for a in subparser(command)._actions if not a.help]
    assert missing == []


def test_audit_help_shows_defaults() -> None:
    text = " ".join(subparser("audit").format_help().split())
    assert "(default: runs/model_calls)" in text
    assert "(default: runs/usage/ledger.jsonl)" in text
    assert "(default: 3)" in text and "(default: auto)" in text
    assert "(default: None)" not in text and "(default: False)" not in text


def test_defaults_stay_out_of_tracked_files() -> None:
    parser = build_parser()
    for argv in (
        ["audit", "t"],
        ["repair", "t", "--evidence", "e", "--out", "o", "--benchmark", "b"],
        ["models", "pending"],
    ):
        ns = parser.parse_args(argv)
        assert ns.store == Path("runs/model_calls"), argv
        assert ns.ledger == Path("runs/usage/ledger.jsonl"), argv
    repair_ns = parser.parse_args(
        ["repair", "t", "--evidence", "e", "--out", "o", "--benchmark", "b"]
    )
    assert repair_ns.publish_dir is None and repair_ns.sandbox == "auto"
    demo = parser.parse_args(["demo"])
    assert demo.ledger == Path("artifacts/usage/ledger.jsonl") and demo.store is None
    assert demo.tasks == Path("examples/demo")
    assert parser.parse_args(["e0-score", "--seed", "1"]).out == Path("runs/e0/results.json")


def test_audit_unknown_adapter(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["audit", "x", "--adapter", "bfcl"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def write_budget(path: Path) -> None:
    path.write_text(
        "cash_usd = 0\nclaude_agent_runs_per_day = 30\nclaude_agent_max_turns = 40\n"
        "claude_single_calls_per_day = 300\nclaude_review_runs_per_day = 6\n"
        "local_model_max_params_b = 8\ndisk_floor_gb = 8\n"
    )


def model_flags(tmp_path: Path) -> list[str]:
    """--store, --ledger, and --budget under ``tmp_path`` (with a budget file)."""
    write_budget(tmp_path / "b.toml")
    return [
        "--store",
        str(tmp_path / "s"),
        "--ledger",
        str(tmp_path / "l.jsonl"),
        "--budget",
        str(tmp_path / "b.toml"),
    ]


def one_task_bench(tmp_path: Path, task: str = "greeting", copy: bool = False) -> Path:
    """A benchmark directory holding one demo task (linked, or copied for editing)."""
    bench = tmp_path / "bench"
    bench.mkdir(exist_ok=True)
    if copy:
        shutil.copytree(DEMO / task, bench / task)
    else:
        (bench / task).symlink_to(DEMO / task)
    return bench


def audit_flags(tmp_path: Path) -> list[str]:
    return [
        "--cache",
        str(tmp_path / "c"),
        "--out",
        str(tmp_path / "o"),
        "--review-queue",
        str(tmp_path / "q"),
        *model_flags(tmp_path),
    ]


def test_audit_pending_models_and_ingest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    common = model_flags(tmp_path)
    one = one_task_bench(tmp_path)
    argv = ["audit", str(one), "--sandbox", "local", "--cache", str(tmp_path / "c")]
    argv += ["--out", str(tmp_path / "o"), *common]
    assert main(argv) == PENDING
    captured = capsys.readouterr()
    assert "pending" in captured.out
    err = captured.err
    store = tmp_path / "s"
    assert "1 model request pending" in err and "requests pending" not in err
    assert f"{store / 'responses'}" in err and "same file name" in err
    assert f"graderproof models ingest --store {store} --ledger {tmp_path / 'l.jsonl'}" in err
    assert f"--budget {tmp_path / 'b.toml'}" in err
    assert "rerun" in err and f"graderproof audit {one}" in err
    assert '"items"' in err
    assert main(["models", "pending", *common]) == 0
    out = capsys.readouterr().out
    req = next((store / "requests").glob("*.json"))
    assert "1 pending" in out
    assert f"{req} unanswered: write {store / 'responses' / req.name}" in out
    assert main(["models", "ingest", *common]) == 0
    assert "ingested 0; 1 still unanswered" in capsys.readouterr().out
    data = json.loads(req.read_text())
    (store / "responses").mkdir()
    bad = {"request": data["hash"], "backend": "t", "model": "m", "items": {}}
    (store / "responses" / req.name).write_text(json.dumps(bad))
    assert main(["models", "pending", *common]) == 0
    assert f"{req} answered" in capsys.readouterr().out
    assert main(["models", "ingest", *common]) == 1
    captured = capsys.readouterr()
    assert "not ingested" in captured.err and "ingested 0; 1 still unanswered" in captured.out
    good = {**bad, "items": {i["id"]: {"requirements": []} for i in data["items"]}}
    (store / "responses" / req.name).write_text(json.dumps(good))
    assert main(["models", "ingest", *common]) == 0
    out = capsys.readouterr().out
    assert "ingested" in out and "ingested 1; 0 still unanswered" in out


def last_line_error(capsys: pytest.CaptureFixture[str]) -> str:
    """The stderr of a command that failed after printing progress notes: the error is
    its last line, and there is no traceback."""
    err = capsys.readouterr().err
    assert "Traceback" not in err
    return err.strip().splitlines()[-1]


def one_line_error(capsys: pytest.CaptureFixture[str]) -> str:
    """The stderr of a refused command: one line, no traceback."""
    err = capsys.readouterr().err
    assert "Traceback" not in err
    lines = err.strip().splitlines()
    assert len(lines) == 1, err
    return lines[0]


def test_audit_input_mistakes_get_one_line_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flags = audit_flags(tmp_path)
    assert main(["audit", str(tmp_path / "nope"), *flags]) == 1
    assert "does not exist" in one_line_error(capsys)
    (tmp_path / "f.txt").write_text("x\n")
    assert main(["audit", str(tmp_path / "f.txt"), *flags]) == 1
    assert "not a directory" in one_line_error(capsys)
    assert main(["audit", str(DEMO / "greeting"), *flags]) == 1
    line = one_line_error(capsys)
    assert "task directory" in line and f"graderproof audit {DEMO}" in line
    (tmp_path / "empty").mkdir()
    assert main(["audit", str(tmp_path / "empty"), *flags]) == 1
    assert "no task directories" in one_line_error(capsys)
    assert not (tmp_path / "s").exists() and not (tmp_path / "o").exists()


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        (lambda d: replace_in(d / "task.toml", '"script"', '"python"'), "kinds: script, module"),
        (lambda d: (d / "instruction.md").unlink(), "instruction.md"),
        (lambda d: replace_in(d / "task.toml", '"solve.sh"', '"solve.py"'), "solve.py"),
        (lambda d: replace_in(d / "task.toml", '"grade.sh"', '"check.sh"'), "check.sh"),
        (lambda d: replace_in(d / "task.toml", "timeout_s = 10", "timeout_s ="), "task.toml"),
    ],
)
def test_broken_task_files_get_one_line_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    edit: Callable[[Path], object],
    expected: str,
) -> None:
    bench = one_task_bench(tmp_path, copy=True)
    edit(bench / "greeting")
    assert main(["audit", str(bench), "--sandbox", "local", *audit_flags(tmp_path)]) == 1
    line = one_line_error(capsys)
    assert expected in line and str(bench / "greeting") in line
    assert not (tmp_path / "s").exists()


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_usage_mistakes_are_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    mistakes = (
        ["audit"],
        ["audit", "x", "--review-batch", "0"],
        ["audit", "x", "--k", "-1"],
        ["audit", "x", "--confirm-runs", "-1"],
        ["audit", "x", "--sandbox", "docker"],
    )
    for argv in mistakes:
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2
        assert "usage:" in capsys.readouterr().err


def test_commands_outside_the_repository_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["demo"]) == 1
    line = one_line_error(capsys)
    assert "examples/demo" in line and "repository root" in line and "--tasks" in line
    for action in ("pending", "ingest"):
        assert main(["models", action]) == 1
        line = one_line_error(capsys)
        assert "budget.toml" in line and "--budget" in line
    assert main(["e0-score", "--seed", "1"]) == 1
    line = one_line_error(capsys)
    assert "toybench/labels.json" in line and "repository root" in line
    monkeypatch.setenv("GRADERPROOF_DEBUG", "1")
    with pytest.raises(FileNotFoundError):
        main(["e0-score", "--seed", "1"])


def test_only_expected_errors_become_one_line() -> None:
    assert user_error(KeyError("k")) is None  # a bug keeps its traceback
    policy = user_error(SandboxPolicyError("demo:x is third-party code; have local")) or ""
    assert policy.endswith("use --sandbox bwrap on a host where bubblewrap works")
    denied = user_error(PermissionError(13, "Permission denied", "/a")) or ""
    assert denied.startswith("Permission denied: /a")
    line = user_error(ValueError("first\nsecond")) or ""
    assert line.startswith("first second") and "GRADERPROOF_DEBUG=1" in line
    assert user_error(OSError("plain")) == "plain (GRADERPROOF_DEBUG=1 shows the traceback)"
    absolute = user_error(FileNotFoundError(2, "No such file or directory", "/a/b")) or ""
    assert absolute == "no such file or directory: /a/b"


def broken_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every bubblewrap command name a binary that does not exist."""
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


def test_an_explicit_sandbox_is_checked_before_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path)
    broken_bwrap(monkeypatch)
    assert main(["audit", str(bench), "--sandbox", "bwrap", *audit_flags(tmp_path)]) == 1
    line = one_line_error(capsys)
    assert "--sandbox bwrap" in line and "could not start /nonexistent/bwrap" in line
    monkeypatch.setattr(
        sb, "launch_problem", lambda box, limits=None: "unshare: unshare failed: denied"
    )
    assert main(["audit", str(bench), "--sandbox", "unshare", *audit_flags(tmp_path)]) == 1
    assert "--sandbox unshare" in one_line_error(capsys)
    assert not (tmp_path / "s").exists() and not (tmp_path / "o").exists()


def test_auto_needs_write_isolation_unless_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path)
    monkeypatch.setattr(sb, "launch_problem", lambda box, limits=None: f"{box.name}: unusable")
    assert main(["audit", str(bench), *audit_flags(tmp_path)]) == 1
    line = one_line_error(capsys)
    assert "write-isolating" in line and "--allow-unisolated" in line
    assert not (tmp_path / "s").exists()
    rc = main(["audit", str(bench), "--allow-unisolated", *audit_flags(tmp_path)])
    assert rc == PENDING
    err = capsys.readouterr().err
    assert err.startswith("graderproof audit: sandbox local: no isolation")


def test_the_chosen_sandbox_is_announced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path)
    monkeypatch.setattr(sb, "launch_problem", lambda box, limits=None: "")
    monkeypatch.setattr(sb.UnshareSandbox, "run", sb.LocalSandbox.run)
    rc = main(["audit", str(bench), "--sandbox", "unshare", *audit_flags(tmp_path)])
    assert rc == PENDING
    first = capsys.readouterr().err.splitlines()[0]
    assert first == (
        "graderproof audit: sandbox unshare-netns: no network, but writes are not isolated"
    )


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


def test_a_launch_failure_stops_the_audit_before_any_model_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path)
    monkeypatch.setattr(sb.LocalSandbox, "run", never_starts)
    assert main(["audit", str(bench), "--sandbox", "local", *audit_flags(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    last = err.strip().splitlines()[-1]
    assert "bench:greeting" in last and "could not start" in last
    assert not (tmp_path / "s").exists() and not (tmp_path / "o").exists()


def test_an_offline_audit_names_the_unanswered_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GRADERPROOF_NO_MODEL_CALLS", "1")
    bench = one_task_bench(tmp_path)
    assert main(["audit", str(bench), "--sandbox", "local", *audit_flags(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    last = err.strip().splitlines()[-1]
    assert "requirements/" in last and "no recorded response" in last
    assert "GRADERPROOF_NO_MODEL_CALLS" in last


def test_third_party_tasks_need_write_isolation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path, copy=True)
    toml = bench / "greeting" / "task.toml"
    toml.write_text("third_party = true\n" + toml.read_text())
    assert main(["audit", str(bench), "--sandbox", "local", *audit_flags(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "write-isolating" in err.strip().splitlines()[-1]
    assert not (tmp_path / "s").exists()


def test_lint_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", str(DEMO)]) == 0
    captured = capsys.readouterr()
    assert "demo:refund" in captured.out and "outcome-only-process" in captured.out
    assert "membership" in captured.out and "grade.py:" in captured.out
    assert "demo:greeting: no smells" in captured.out
    assert "triage" in captured.err and "never a finding" in captured.err
    assert main(["lint", str(DEMO), "--json"]) == 0
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert {r["task"] for r in rows} == {
        "demo:classify",
        "demo:greeting",
        "demo:refund",
        "demo:status-json",
        "demo:word-stats",
    }
    assert all(set(r) == {"task", "score", "smells"} for r in rows)
    assert main(["lint", str(DEMO / "refund")]) == 1
    assert "task directory" in one_line_error(capsys)


def test_demo_command_and_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    name = "demo_output.macos.txt" if sys.platform == "darwin" else "demo_output.txt"  # D66
    golden = ROOT / "tests" / "golden" / name
    base = [
        "demo",
        "--tasks",
        str(ROOT / "examples" / "demo"),
        "--ledger",
        str(ROOT / "artifacts" / "usage" / "ledger.jsonl"),
        "--budget",
        str(ROOT / "budget.toml"),
    ]
    assert main([*base, "--check", str(golden)]) == 0
    out, err = capsys.readouterr()
    assert out == golden.read_text()
    notes = err.strip().splitlines()
    assert any("graderproof demo: auditing the demo tasks in" in n for n in notes), err
    assert notes[-1] == f"graderproof demo: output matches {golden}"
    assert main([*base, "--store", str(DEMO / "model_store"), "--check", str(golden)]) == 0
    capsys.readouterr()
    wrong = tmp_path / "wrong.txt"
    wrong.write_text("nope\n")
    assert main([*base, "--check", str(wrong)]) == 1
    assert "differs" in capsys.readouterr().err
    empty = tmp_path / "tasks"
    empty.mkdir()
    (empty / "g").symlink_to(ROOT / "examples" / "demo" / "greeting")
    demo_empty = ["demo", "--tasks", str(empty), "--budget", str(ROOT / "budget.toml")]
    assert main([*demo_empty, "--ledger", str(tmp_path / "l")]) == 1
    assert "--ledger" in one_line_error(capsys)
    (tmp_path / "l").write_text("")
    assert main([*demo_empty, "--ledger", str(tmp_path / "l")]) == 1
    assert "recorded response missing" in last_line_error(capsys)
    assert main([*base, "--store", str(tmp_path / "no-store")]) == 1
    assert "recorded response missing" in last_line_error(capsys)


def test_e0_score_writes_under_runs_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    args = ["e0-score", "--audit", str(ROOT / "artifacts" / "e0")]
    args += ["--labels", str(ROOT / "toybench" / "labels.json")]
    args += ["--labels-sha256", str(ROOT / "toybench" / "labels.sha256")]
    args += ["--adjudication", str(ROOT / "artifacts" / "e0" / "adjudication.json")]
    assert main([*args, "--seed", "2026", "--replicates", "50"]) == 0
    assert (tmp_path / "runs" / "e0" / "results.json").exists()
    assert "wrote runs/e0/results.json" in capsys.readouterr().err


def test_confirmatory_runs_need_a_prereg_and_a_clean_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prereg").mkdir()
    (tmp_path / "prereg" / "0001-x.md").write_text("frozen\n")
    (tmp_path / "notes.md").write_text("x\n")

    def ns(prereg: str | None) -> argparse.Namespace:
        return argparse.Namespace(prereg=prereg)

    assert "--prereg" in confirmatory_refusal(ns(None), [])
    assert "--prereg" in confirmatory_refusal(ns("notes.md"), [])
    assert "--prereg" in confirmatory_refusal(ns("prereg/0002-missing.md"), [])
    assert "uncommitted" in confirmatory_refusal(ns("prereg/0001-x.md"), ["src/a.py"])
    assert "sandbox" in confirmatory_refusal(ns("prereg/0001-x.md"), [], isolated=False)
    assert confirmatory_refusal(ns("prereg/0001-x.md"), []) == ""
    assert parse_env(["A=1", "B=x=y"]) == {"A": "1", "B": "x=y"}
    with pytest.raises(SystemExit):
        parse_env(["novalue"])


def test_sample_check_and_substitute(tmp_path: Path) -> None:
    sample = tmp_path / "sample.json"
    sample.write_text(json.dumps({"benchmarks": {"b": {"frame": 9, "tasks": ["x", "y"]}}}))
    assert sample_check(sample, "b", ["y", "x"]) == (9, "")
    population, refusal = sample_check(sample, "b", ["x", "z"])
    assert population == 9 and "missing ['y']" in refusal and "extra ['z']" in refusal
    assert "cannot read" in sample_check(sample, "other", ["x"])[1]
    assert "cannot read" in sample_check(tmp_path / "nope.json", "b", [])[1]
    assert parse_substitute(None) is None
    assert parse_substitute("terminal-bench=D18") == {
        "benchmark": "terminal-bench",
        "decision": "D18",
    }
    with pytest.raises(SystemExit):
        parse_substitute("terminal-bench")
    ns = argparse.Namespace(sample=None, confirmatory=True, target="t")
    assert task_refusal(ns, ["a"], third_party=True) == (
        1,
        "a confirmatory third-party audit needs --sample",
    )
    assert task_refusal(ns, ["a"], third_party=False) == (1, "")


def test_audit_refuses_tasks_outside_the_sample(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sample = tmp_path / "sample.json"
    sample.write_text(json.dumps({"benchmarks": {"demo": {"frame": 5, "tasks": ["classify"]}}}))
    args = ["audit", "examples/demo", "--sandbox", "local", "--sample", str(sample)]
    args += ["--store", str(tmp_path / "store"), "--ledger", str(tmp_path / "l.jsonl")]
    assert main(args) == 1
    assert "tasks differ from the sample" in capsys.readouterr().err


def test_a_confirmatory_audit_needs_a_prereg(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench = one_task_bench(tmp_path)
    argv = ["audit", str(bench), "--sandbox", "local", "--confirmatory", *audit_flags(tmp_path)]
    assert main(argv) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "--prereg" in err.strip().splitlines()[-1]
    assert not (tmp_path / "s").exists() and not (tmp_path / "o").exists()


def flagged(key: str, accept: bool, reject: bool) -> argparse.Namespace:
    return argparse.Namespace(
        task_key=key, task_hash=f"h-{key}", false_accept=accept, false_reject=reject
    )


def test_audit_report_counts_and_hides_third_party_names(tmp_path: Path) -> None:
    results = [flagged("b:one", True, False), flagged("b:two", False, True)]
    aggregate = {"n_tasks": 4, "n_scorable": 2, "n_flaky": 1, "n_reference_rejected": 1}
    ev = tmp_path / "ev"
    text = audit_report(results, aggregate, tmp_path, ev, third_party=False)
    assert text.splitlines()[0] == (
        "graderproof audit: 4 tasks audited, 2 scorable (not scored: 1 with a grader that is "
        "flaky on the reference; 1 with a grader that rejects the reference)"
    )
    assert f"false accept: b:one ({ev / 'h-b:one.json'})" in text
    assert f"false reject: b:two ({ev / 'h-b:two.json'})" in text
    private = audit_report(results, aggregate, tmp_path, ev, third_party=True)
    assert "b:one" not in private and "b:two" not in private
    assert "task names are not shown for third-party tasks" in private


def test_repair_report_names_unrepaired_tasks_only_when_public(tmp_path: Path) -> None:
    tasks = {"b:one": argparse.Namespace(key="b:one", key_hash="0123456789abcdef")}
    summary = {
        "tasks_with_survivors": 1,
        "repaired": [],
        "unrepaired": [{"task_hash": "0123456789abcdef", "reason": "no repairable requirement"}],
    }
    public = repair_report(summary, tasks, tmp_path, public=True)
    assert "repaired 0, unrepaired 1 (of 1 task with a surviving violating variant)" in public
    assert "unrepaired b:one: no repairable requirement" in public
    private = repair_report(summary, tasks, tmp_path, public=False)
    assert "b:one" not in private and "unrepaired 0123456789ab: " in private
