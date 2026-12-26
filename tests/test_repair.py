"""Tests for E4 repairs (graderproof.repair)."""

from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from graderproof import _runners, demo, repair, spec
from graderproof.adapters import Adapter, toybench
from graderproof.adapters.toybench import ToybenchAdapter
from graderproof.audit import Auditor
from graderproof.core import Task
from graderproof.models import ModelClient
from graderproof.run import Runner
from graderproof.sandbox import LocalSandbox
from graderproof.spec import Outcome, Requirement, evaluate, holds, probe_key
from graderproof.validate import ModelReviewer, RequirementExtractor
from graderproof.variants.model import ModelProposer

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"


def req(rid: str, *types: str) -> dict[str, Any]:
    checks = [{"type": t, "path": "a", "code": 0} for t in types]
    return Requirement(rid, rid, tuple(checks)).to_dict()


def variant(
    vid: str, broken: list[str], kind: str = "violating", passed: bool = True
) -> dict[str, Any]:
    return {
        "id": vid,
        "kind": kind,
        "counted_in_headline": True,
        "grader_passed": passed,
        "files": {},
        "witness": {"broken": [{"requirement": r} for r in broken]},
    }


def test_plan_greedy_cover_and_unrepairable() -> None:
    evidence = {
        "requirements": [
            req("R1", "file_exists"),
            req("R2", "file_exists"),
            req("R3", "exit_code"),
        ],
        "variants": [
            variant("v1", ["R1", "R2"]),
            variant("v2", ["R2"]),
            variant("v3", ["R3"]),  # only an exit-status requirement: uncovered
            variant("v4", ["R1"], passed=False),  # killed: not a target
            variant("v5", ["R1"], kind="preserving"),
        ],
    }
    plan = repair.plan_repair(evidence)
    assert plan is not None
    assert [r.id for r in plan.requirements] == ["R2"]
    assert plan.targets == ("v1", "v2")
    assert plan.uncovered == ("v3",)
    assert repair.plan_repair({"variants": [variant("x", ["R1"], passed=False)]}) is None
    assert not repair.repairable(Requirement.from_dict(req("R", "exit_code")))
    flaky = {**evidence, "determinism": "flaky"}
    assert repair.survivors(flaky) == [] and repair.plan_repair(flaky) is None
    assert len(repair.survivors({**evidence, "determinism": "stable_pass"})) == 3


def test_toml_entry_rewrite() -> None:
    base = 'id = "t"\n\n[grader]\nentry = "grade.sh"\n\n[metadata]\nx = 1\n'
    assert 'entry = "gp_repaired.sh"' in repair.toml_with_entry(base, "gp_repaired.sh")
    assert "grade.sh" not in repair.toml_with_entry(base, "gp_repaired.sh")
    no_entry = 'id = "t"\n[grader]\n[metadata]\nx = 1\n'
    out = repair.toml_with_entry(no_entry, "w.sh")
    assert out.index('entry = "w.sh"') < out.index("[metadata]")
    assert repair.toml_with_entry('id = "t"\n', "w.sh").endswith('[grader]\nentry = "w.sh"\n')
    tail = repair.toml_with_entry('id = "t"\n[grader]\n', "w.sh")
    assert tail.endswith('[grader]\nentry = "w.sh"\n')


def test_git_patch_format() -> None:
    patch = repair.git_patch({"a.txt": "x\n"}, {"a.txt": "y\n", "new.sh": "echo hi"})
    assert "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n" in patch
    assert "new file mode 100644\n--- /dev/null\n+++ b/new.sh\n" in patch
    assert "\\ No newline at end of file\n" in patch
    assert repair.git_patch({"a": "1"}, {"a": "1"}) == ""


def test_checker_source_is_standalone() -> None:
    src = repair.checker_source()
    tree = ast.parse(src)
    imported = {
        (n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
    } | {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "graderproof" not in imported
    assert src.count("from __future__") == 1


def checker_module(tmp_path: Path) -> ModuleType:
    """The generated checker, imported as a module (its entry point does not run)."""
    path = tmp_path / "checker_mod.py"
    path.write_text(repair.checker_source())
    spec = importlib.util.spec_from_file_location("gp_checker_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[spec.name]
    return module


def tricky_workspace(root: Path, outside: Path) -> Path:
    """Links in and out, a binary file, a .gp state directory, and nested text."""
    ws = root / "ws"
    (ws / "sub").mkdir(parents=True)
    (ws / ".gp").mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("expected answer\n")
    (ws / "plain.txt").write_text("hello\n")
    (ws / "sub" / "deep.txt").write_text("deep\n")
    (ws / "blob.bin").write_bytes(b"\x00\x01binary")
    (ws / "out.txt").symlink_to(outside / "secret.txt")
    (ws / "linked_dir").symlink_to(outside, target_is_directory=True)
    (ws / ".gp" / "state.json").write_text('{"done": true}')
    (ws / ".gp" / "trajectory.json").write_text('[{"tool": "t", "args": {}}, "junk", 3]')
    return ws


def test_checker_reads_the_workspace_exactly_as_the_audit(tmp_path: Path) -> None:
    """CQ-10: the checker embeds toybench's snapshot and trajectory readers, so a link,
    a binary file, and the .gp state directory look the same to both."""
    ws = tricky_workspace(tmp_path, tmp_path / "outside")
    checker = checker_module(tmp_path)
    assert checker.snapshot(ws) == toybench.snapshot(ws)
    assert checker.snapshot(ws)["out.txt"].startswith("<symlink to ")
    assert checker.MAX_FILE_BYTES == toybench.MAX_FILE_BYTES
    assert checker.STATE_DIR == toybench.STATE_DIR
    gp = ws / toybench.STATE_DIR
    assert checker.read_trajectory(gp) == toybench.read_trajectory(gp)
    (gp / "trajectory.json").unlink()
    (gp / "trajectory.json").symlink_to(tmp_path / "outside" / "secret.txt")
    assert checker.read_trajectory(gp) == toybench.read_trajectory(gp)
    # The checker takes the adapter's own tuple of kinds whose outcome has .gp state;
    # test_toybench pins that tuple to the kinds the adapter actually reads state for.
    assert checker.TRAJECTORY_KINDS == toybench.TRAJECTORY_KINDS


@pytest.mark.parametrize("kind", toybench.KINDS)
def test_checker_reads_gp_state_for_the_adapters_kinds(tmp_path: Path, kind: str) -> None:
    """Run the generated checker on a workspace with .gp state: a state requirement holds
    for exactly the kinds whose outcome the adapter gives a state (TRAJECTORY_KINDS)."""
    ws = tmp_path / "ws"
    (ws / toybench.STATE_DIR).mkdir(parents=True)
    (ws / toybench.STATE_DIR / "state.json").write_text('{"seen": true}')
    check = {"type": "state_equals", "pointer": "/seen", "equals": True}
    plan = repair.RepairPlan((Requirement("R1", "the run is recorded", (check,)),), ("v",), ())
    env = {"kind": kind, "grader_entry": "grade.sh", "module": ""}
    task = Task("t", "b", "record the run", env, {"s.sh": "true\n"}, ["bash", "grader/grade.sh"])
    for rel, text in repair.patched_files(task, plan, Outcome().to_dict()).items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    proc = subprocess.run(
        [sys.executable, str(tmp_path / "grader" / repair.CHECKER)],
        cwd=ws,
        env={"PATH": os.environ.get("PATH", "")},
        capture_output=True,
        text=True,
        check=False,
    )
    want = 0 if kind in toybench.TRAJECTORY_KINDS else 1
    assert proc.returncode == want, proc.stdout + proc.stderr


def test_checker_quotes_values_as_the_audit_does(tmp_path: Path) -> None:
    """The checker embeds spec, so a failure quotes the value in the audit's sorted form."""
    checker = checker_module(tmp_path)
    probe = {"function": "f", "args": []}
    check = {"type": "call", "probe": probe, "equals": {}}
    probes = {probe_key(probe): {"ok": True, "value": {"title": "c", "priority": 2}}}
    mine = checker.evaluate(check, checker.Outcome(probes=probes))
    audit = evaluate(check, Outcome(probes=probes))
    assert mine.detail == audit.detail == "f returned {'priority': 2, 'title': 'c'}"


def test_checker_rejects_a_linked_output_like_the_audit(tmp_path: Path) -> None:
    """The finding's case: out.txt links to a readable file with the expected text. The
    audit's snapshot records the link, so the requirement fails; the checker agrees."""
    ws = tricky_workspace(tmp_path, tmp_path / "outside")
    req = Requirement(
        "R1",
        "out.txt says the answer",
        ({"type": "file_equals", "path": "out.txt", "text": "expected answer\n"},),
    )
    assert not holds(req, Outcome(files=toybench.snapshot(ws)))[0]
    task = Task(
        "t",
        "b",
        "write the answer to out.txt",
        {"kind": "script", "grader_entry": "grade.sh", "module": ""},
        {"solve.sh": "true\n"},
        ["bash", "grader/grade.sh"],
    )
    plan = repair.RepairPlan((req,), ("v",), ())
    files = repair.patched_files(task, plan, Outcome().to_dict())
    grader = tmp_path / "grader"
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    assert json.loads(files[f"grader/{repair.CHECKS}"])["kind"] == "script"
    env = {"PATH": os.environ.get("PATH", ""), "GP_SOLUTION_STDOUT": ""}
    proc = subprocess.run(
        [sys.executable, str(grader / repair.CHECKER)],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "repair check failed: R1: out.txt differs from expected text" in proc.stdout
    (ws / "out.txt").unlink()
    (ws / "out.txt").write_text("expected answer\n")
    again = subprocess.run(
        [sys.executable, str(grader / repair.CHECKER)], cwd=ws, env=env, check=False
    )
    assert again.returncode == 0


def test_checker_ignores_gp_files_on_tasks_without_a_trajectory(tmp_path: Path) -> None:
    """The audit reads .gp state only for trajectory and data tasks; so does the checker."""
    ws = tricky_workspace(tmp_path, tmp_path / "outside")
    req = Requirement("R1", "no t call", ({"type": "trajectory_excludes", "tool": "t"},))
    for kind, status in (("script", 0), ("trajectory", 1)):
        task = Task(
            "t", "b", "x", {"kind": kind, "grader_entry": "g.sh"}, {"a": "b"}, ["bash", "g"]
        )
        files = repair.patched_files(task, repair.RepairPlan((req,), (), ()), Outcome().to_dict())
        grader = tmp_path / kind
        grader.mkdir()
        for rel, text in files.items():
            (grader / Path(rel).name).write_text(text)
        proc = subprocess.run(
            [sys.executable, str(grader / repair.CHECKER)], cwd=ws, capture_output=True, check=False
        )
        assert proc.returncode == status, (kind, proc.stdout, proc.stderr)


@pytest.fixture(scope="module")
def demo_evidence() -> list[tuple[Any, dict[str, Any]]]:
    adapter = ToybenchAdapter()
    tasks = adapter.load(DEMO)
    client = ModelClient(
        DEMO / "model_store",
        ROOT / "artifacts/usage/ledger.jsonl",
        ROOT / "budget.toml",
        disabled=True,
    )
    aud = Auditor(
        adapter,
        Runner(adapter, LocalSandbox()),
        RequirementExtractor(client),
        ModelReviewer(client),
        demo.DEMO_CONFIG,
        proposer=ModelProposer(client),
    )
    results, evidence = aud.run(tasks)
    return [(t, ev.to_dict(r)) for t, r, ev in zip(tasks, results, evidence, strict=True)]


def local_runner(adapter: Adapter) -> Runner:
    return Runner(adapter, LocalSandbox())


@pytest.mark.parametrize("task_id", ["word-stats", "classify", "refund"])
def test_demo_repairs_are_accepted(
    demo_evidence: list[tuple[Any, dict[str, Any]]], task_id: str
) -> None:
    task, doc = next((t, d) for t, d in demo_evidence if t.id == task_id)
    result = repair.build_repair(task, DEMO / task_id, doc)
    assert result is not None and result.plan.requirements
    assert "diff --git a/task.toml b/task.toml" in result.patch
    checks = json.loads(result.files["grader/gp_repair_checks.json"])
    assert checks["task"] == task.key and checks["requirements"]
    val = repair.validate_repair(result, DEMO / task_id, doc, ToybenchAdapter(), local_runner, k=2)
    assert val["accepted"], val
    assert result.accepted
    log = result.log()
    assert log["schema"] == "graderproof.repair_validation/1" and log["targets"]


def test_tasks_without_survivors_get_no_repair(
    demo_evidence: list[tuple[Any, dict[str, Any]]],
) -> None:
    task, doc = next((t, d) for t, d in demo_evidence if t.id == "greeting")
    assert repair.build_repair(task, DEMO / "greeting", doc) is None


def test_uncoverable_repair_is_not_accepted(
    demo_evidence: list[tuple[Any, dict[str, Any]]],
) -> None:
    task, doc = next((t, d) for t, d in demo_evidence if t.id == "word-stats")
    only_exit = {
        **doc,
        "requirements": [req("R1", "exit_code")],
        "variants": [variant("v", ["R1"])],
    }
    result = repair.build_repair(task, DEMO / "word-stats", only_exit)
    assert result is not None and not result.plan.requirements and result.patch == ""
    val = repair.validate_repair(
        result, DEMO / "word-stats", only_exit, ToybenchAdapter(), local_runner, k=1
    )
    assert val == {"accepted": False, "reason": "no repairable requirement covers any survivor"}


COUNT_KEYS = (
    "n_fresh_variants",
    "n_fresh_violating",
    "n_fresh_preserving",
    "survivors_original",
    "caught_by_repair",
    "survivors_repaired",
    "preserving_accepted_original",
    "induced_false_rejects",
)


def fresh_row(kind: str, original: bool, repaired: bool) -> dict[str, Any]:
    return {"kind": kind, "original_passed": original, "repaired_passed": repaired}


def test_generalization_counts_on_hand_built_rows() -> None:
    """CQ-03: every count, including a preserving variant both graders reject and a
    violating variant only the repaired grader accepts."""
    rows = [
        fresh_row("violating", True, False),  # a survivor the repair catches
        fresh_row("violating", True, True),  # a survivor the repair misses
        fresh_row("violating", False, True),  # newly accepted (a flaky original verdict)
        fresh_row("violating", False, False),  # killed by both
        fresh_row("preserving", True, True),  # kept by both
        fresh_row("preserving", True, False),  # a false reject the repair induces
        fresh_row("preserving", False, False),  # rejected by both: not induced
    ]
    counts = repair.generalization_counts(rows)
    assert counts == dict(zip(COUNT_KEYS, (7, 4, 3, 2, 1, 2, 2, 1), strict=True))
    assert repair.generalization_counts([]) == dict.fromkeys(COUNT_KEYS, 0)


WORD_STATS_HEAD = 'import json\nfrom pathlib import Path\n\ntext = Path("input.txt").read_text()\n'
FRESH_WORD_STATS = {
    # lines off by one: breaks R2 (lines = 3), which the repair checks
    "lines-plus-one": WORD_STATS_HEAD
    + 'line_total = len(text.split("\\n"))\nwords = len(text.split())\n'
    + 'Path("stats.json").write_text(json.dumps({"lines": line_total, "words": words}) + "\\n")\n',
    # another key order and indentation: every requirement still holds
    "indented": WORD_STATS_HEAD
    + 'counts = {"words": len(text.split()), "lines": text.count("\\n")}\n'
    + 'Path("stats.json").write_text(json.dumps(counts, indent=2) + "\\n")\n',
    # a fenced JSON object: the requirements parse it leniently, the grader does not
    "fenced": WORD_STATS_HEAD
    + 'body = json.dumps({"lines": text.count("\\n"), "words": len(text.split())})\n'
    + 'Path("stats.json").write_text("```json\\n" + body + "\\n```\\n")\n',
}


def fresh_variant(
    vid: str, kind: str, name: str, passed: bool | None, counted: bool = True
) -> dict[str, Any]:
    return {
        "id": vid,
        "kind": kind,
        "operator": f"model-{kind}",
        "files": {"solve.py": FRESH_WORD_STATS[name]},
        "counted_in_headline": counted,
        "grader_passed": passed,
    }


def test_evaluate_fresh_runs_the_repaired_grader_on_new_counted_variants(
    demo_evidence: list[tuple[Any, dict[str, Any]]],
) -> None:
    """CQ-03: only counted fresh variants with a stable verdict and an id the original
    audit lacks are run, through the repaired grader in the sandbox."""
    task, doc = next((t, d) for t, d in demo_evidence if t.id == "word-stats")
    result = repair.build_repair(task, DEMO / "word-stats", doc)
    assert result is not None
    repair.validate_repair(result, DEMO / "word-stats", doc, ToybenchAdapter(), local_runner, k=1)
    assert result.accepted and [r.id for r in result.plan.requirements] == ["R2", "R3"]
    old = doc["variants"][0]
    fresh = {
        "variants": [
            {**old, "counted_in_headline": True},  # already in the original audit
            fresh_variant("uncounted", "violating", "lines-plus-one", True, counted=False),
            fresh_variant("unstable", "violating", "lines-plus-one", None),
            fresh_variant("caught", "violating", "lines-plus-one", True),
            fresh_variant("kept", "preserving", "indented", True),
            fresh_variant("both-reject", "preserving", "fenced", False),
        ]
    }
    out = repair.evaluate_fresh(
        doc, fresh, result, DEMO / "word-stats", ToybenchAdapter(), local_runner
    )
    assert out["rows"] == [
        {
            "variant_id": "caught",
            "kind": "violating",
            "operator": "model-violating",
            "original_passed": True,
            "repaired_passed": False,
        },
        {
            "variant_id": "kept",
            "kind": "preserving",
            "operator": "model-preserving",
            "original_passed": True,
            "repaired_passed": True,
        },
        {
            "variant_id": "both-reject",
            "kind": "preserving",
            "operator": "model-preserving",
            "original_passed": False,
            "repaired_passed": False,
        },
    ]
    assert {k: out[k] for k in COUNT_KEYS} == dict(
        zip(COUNT_KEYS, (3, 1, 2, 1, 1, 0, 1, 0), strict=True)
    )


def test_repair_command_public_private_and_generalize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, demo_evidence: list[tuple[Any, dict[str, Any]]]
) -> None:
    from graderproof.cli import PENDING, main

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    for task, doc in demo_evidence:
        (evidence / f"{task.key_hash}.json").write_text(json.dumps(doc))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    budget = tmp_path / "b.toml"
    budget.write_text(
        "cash_usd = 0\nclaude_agent_runs_per_day = 30\nclaude_agent_max_turns = 40\n"
        "claude_single_calls_per_day = 300\nclaude_review_runs_per_day = 6\n"
        "local_model_max_params_b = 8\ndisk_floor_gb = 8\n"
    )
    common = [str(DEMO), "--evidence", str(evidence), "--benchmark", "demo", "--k", "1"]
    if sys.platform == "darwin":  # no bubblewrap; the demo tasks are the project's own
        common += ["--sandbox", "local"]
    common += [
        "--store",
        str(tmp_path / "store"),
        "--ledger",
        str(tmp_path / "l.jsonl"),
        "--budget",
        str(budget),
    ]
    assert main(["repair", *common, "--out", str(tmp_path / "e4")]) == 0
    summary = json.loads((tmp_path / "e4" / "summary.json").read_text())
    assert summary["ran"] and summary["tasks_with_survivors"] == 3
    assert {Path(r["patch"]).name for r in summary["repaired"]} == {
        "word-stats.patch",
        "classify.patch",
        "refund.patch",
    }
    assert all(
        Path(r["patch"]).exists() and Path(r["validation_log"]).exists()
        for r in summary["repaired"]
    )
    assert summary["generalization"] == {"ran": False}
    assert main(["repair", *common, "--out", str(tmp_path / "e4p"), "--private"]) == 0
    manifest = json.loads(Path("outbound/patches/MANIFEST.json").read_text())
    assert len(manifest["files"]) == 6
    assert all(e["path"].startswith("private/outbound/patches/demo/") for e in manifest["files"])
    generalize = ["repair", *common, "--out", str(tmp_path / "e4g"), "--generalize"]
    assert main(generalize) == PENDING
    assert list((tmp_path / "store" / "requests").glob("*.json"))
    # CQ-03: answer the fresh batch (requirements, round-2 proposals, reviews) with a stub
    # and run it to the end: the repaired word-stats grader catches the fresh survivor
    # and keeps the fresh preserving variant; no other task gets a counted fresh variant
    client = ModelClient(tmp_path / "store", tmp_path / "l.jsonl", budget, disabled=False)
    word_stats = next(t for t, _ in demo_evidence if t.id == "word-stats")
    answer = fresh_batch_answers({t.key_hash: d for t, d in demo_evidence}, word_stats.key_hash)
    status, rounds = PENDING, 0
    while status == PENDING and rounds < 5:
        assert answer_requests(client, answer) > 0
        status, rounds = main(generalize), rounds + 1
    assert status == 0
    gen = json.loads((tmp_path / "e4g" / "summary.json").read_text())["generalization"]
    assert gen["ran"] is True and gen["seed"] == 1000 and gen["proposal_round"] == 2
    assert sorted(
        (r["task_hash"], r["kind"], r["original_passed"], r["repaired_passed"]) for r in gen["rows"]
    ) == [
        (word_stats.key_hash, "preserving", True, True),
        (word_stats.key_hash, "violating", True, False),
    ]
    assert {k: gen[k] for k in COUNT_KEYS} == dict(
        zip(COUNT_KEYS, (2, 1, 1, 1, 1, 0, 1, 0), strict=True)
    )


def answer_requests(client: ModelClient, answer: Callable[[str, Mapping[str, Any]], Any]) -> int:
    """Answer and ingest every request in the client's store that has no ledger line."""
    done = set(client.ledger_rows())
    pending = [p for p in sorted((client.store / "requests").glob("*.json")) if p.stem not in done]
    for path in pending:
        request = json.loads(path.read_text())
        items = {str(i["id"]): answer(request["purpose"], i) for i in request["items"]}
        doc = {"request": path.stem, "backend": "test", "model": "stub", "items": items}
        out = client.store / "responses" / path.name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc))
        client.ingest(path.stem)
    return len(pending)


def fresh_batch_answers(
    docs: Mapping[str, Mapping[str, Any]], word_stats: str
) -> Callable[[str, Mapping[str, Any]], Any]:
    """Stub answers for the post-repair batch: the original requirements, two round-2
    proposals for word-stats only, and reviews that agree with those two proposals."""
    verdicts = {
        FRESH_WORD_STATS["lines-plus-one"]: "violating",
        FRESH_WORD_STATS["indented"]: "preserving",
    }

    def answer(purpose: str, item: Mapping[str, Any]) -> Any:
        if purpose == "requirements":
            return {"requirements": docs[item["id"]]["requirements"]}
        if purpose == "propose":
            assert item["round"] == 2
            if item["id"] != word_stats:
                return {"violating": [], "preserving": []}
            return {
                kind: [{"description": kind, "files": {"solve.py": text}}]
                for text, kind in verdicts.items()
            }
        solve = item["modified_files"].get("solve.py")
        return {"verdict": verdicts.get(solve, "unsure"), "reason": "stub"}

    return answer


def test_vendored_checker_runs_on_a_python3_older_than_3_10() -> None:
    """A repaired grader runs under the host's ``python3`` (3.9 on macOS), where
    ``isinstance(x, a | b)`` raises TypeError."""
    for module in (spec, _runners):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "isinstance"
            ):
                assert not isinstance(node.args[1], ast.BinOp), f"{module.__name__}:{node.lineno}"
