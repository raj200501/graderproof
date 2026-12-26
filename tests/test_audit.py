"""End-to-end tests: the audit pipeline, banked outputs, and the offline demo."""

from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
import ship_check as sc

from graderproof import audit, demo
from graderproof.adapters.toybench import ToybenchAdapter
from graderproof.audit import (
    AuditConfig,
    Auditor,
    content_key,
    context_for,
    dirty_paths,
    duplicate_variants,
    git_sha,
    provenance,
    solution_failure,
    write_outputs,
    write_review_queue,
)
from graderproof.core import Determinism, Task, Validation, Variant, VariantKind
from graderproof.models import ModelClient, PendingWorkError
from graderproof.run import Runner
from graderproof.sandbox import LocalSandbox
from graderproof.score import TaskResult, VariantResult
from graderproof.spec import Outcome, probes_of
from graderproof.validate import WITNESS_VALIDATOR, ModelReviewer, RequirementExtractor
from graderproof.variants.model import ModelProposer

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"
LEDGER = ROOT / "artifacts" / "usage" / "ledger.jsonl"
BUDGET = ROOT / "budget.toml"
# BSD wc pads its count, so macOS has its own golden output (DECISIONS.md D66).
GOLDEN = (
    ROOT
    / "tests"
    / "golden"
    / ("demo_output.macos.txt" if sys.platform == "darwin" else "demo_output.txt")
)


def auditor(tmp_path: Path, store: Path, disabled: bool = True) -> Auditor:
    adapter = ToybenchAdapter()
    client = ModelClient(store, LEDGER, BUDGET, disabled=disabled)
    return Auditor(
        adapter,
        Runner(adapter, LocalSandbox(), cache_dir=tmp_path / "cache"),
        RequirementExtractor(client),
        ModelReviewer(client),
        demo.DEMO_CONFIG,
    )


def test_demo_matches_golden_without_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo, "demo_sandbox", LocalSandbox)
    assert demo.run_demo(DEMO, DEMO / "model_store", LEDGER, BUDGET) == GOLDEN.read_text()


def g6_on(root: Path, rows: Sequence[Mapping[str, Any]]) -> sc.Result:
    """Gate G6 on one audit directory holding ``rows`` as its variants.jsonl."""
    path = root / "artifacts" / "audit" / "demo" / "variants.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    ctx = sc.Ctx(origin=root, work=root / "work", fast=True)
    ctx.clone = root
    return sc.g6_validation_integrity(ctx)


def test_audit_writes_public_and_evidence_outputs(tmp_path: Path) -> None:
    tasks = ToybenchAdapter().load(DEMO)
    results, evidence = auditor(tmp_path, DEMO / "model_store").run(tasks)
    summary = write_outputs(
        results,
        evidence,
        tmp_path / "pub",
        tmp_path / "ev",
        demo.DEMO_CONFIG,
        {"benchmark": "demo"},
        public_task_ids=True,
    )
    assert summary["schema"] == "graderproof.audit/1" and summary["n_sampled"] == 5
    assert (
        summary["provenance"]["config_hash"]
        and summary["bootstrap"]["B"] == demo.DEMO_CONFIG.replicates
    )
    tasks_rows = [
        json.loads(x) for x in (tmp_path / "pub" / "tasks.jsonl").read_text().splitlines()
    ]
    assert {r["task"] for r in tasks_rows} == {t.key for t in tasks}
    variants = [
        json.loads(x) for x in (tmp_path / "pub" / "variants.jsonl").read_text().splitlines()
    ]
    assert all("files" not in v for v in variants)
    headline = [v for v in variants if v["counted_in_headline"]]
    assert headline and all(len(v["witness_sha256"]) == 64 for v in headline)
    # NC-17: the review label names the backend and model the ledger records for the
    # recorded demo answers, and G6 still finds two distinct validators per headline row
    ledger = [json.loads(x) for x in LEDGER.read_text().splitlines() if x.strip()]
    stems = {p.stem for p in (DEMO / "model_store" / "responses").glob("*.json")}
    answered = {
        f"model:{r['backend']}:{r['model']}/review/v1"
        for r in ledger
        if r["request"] in stems and r["purpose"] == "review"
    }
    names = {x["validator"] for v in variants for x in v["validations"]}
    assert names == {WITNESS_VALIDATOR, *answered} and len(answered) == 1
    assert g6_on(tmp_path / "g6", variants).ok
    banked_form = [
        {
            **v,
            "validations": [
                {**x, "validator": "model:claude-subagent/review/v1"}
                if x["validator"] != WITNESS_VALIDATOR
                else x
                for x in v["validations"]
            ],
        }
        for v in headline[:3]
    ]
    mixed = g6_on(tmp_path / "g6-mixed", [*banked_form, *variants[3:]])
    assert mixed.ok, mixed.evidence
    ev = json.loads(next((tmp_path / "ev").glob("*.json")).read_text())
    assert ev["schema"] == "graderproof.evidence/1" and ev["variants"][0]["files"]
    write_outputs(
        results,
        evidence,
        tmp_path / "pub2",
        tmp_path / "ev2",
        demo.DEMO_CONFIG,
        {},
        public_task_ids=False,
    )
    assert all(
        "task" not in json.loads(x)
        for x in (tmp_path / "pub2" / "tasks.jsonl").read_text().splitlines()
    )


def test_audit_reports_pending_requests(tmp_path: Path) -> None:
    tasks = ToybenchAdapter().load(DEMO)[:1]
    with pytest.raises(PendingWorkError) as exc:
        auditor(tmp_path, tmp_path / "empty_store", disabled=False).run(tasks)
    assert len(exc.value.hashes) == 1
    assert list((tmp_path / "empty_store" / "requests").glob("*.json"))


def test_context_and_provenance() -> None:
    task = ToybenchAdapter().load(DEMO)[-1]
    ref = Outcome(
        files={
            "input.txt": task.environment["workspace_files"]["input.txt"],
            "stats.json": '{"a": 1}',
        },
        stdout="",
    )
    ctx = context_for(task, ref, {"solve.py": "python"})
    assert (
        ctx.outputs == ["stats.json"]
        and ctx.json_outputs == ["stats.json"]
        and not ctx.stdout_nonempty
    )
    prov = provenance(AuditConfig(), {"x": 1})
    assert prov["x"] == 1 and prov["git_sha"] == git_sha()
    assert git_sha(Path("/")) == "unknown"


Kind = VariantKind | None


def queued(kind: VariantKind, a: Kind, b: Kind, n: int) -> VariantResult:
    v = Variant("t", kind, f"op{n}", "", {"f": str(n)}, {"w": 1})
    v = v.with_validation(Validation("witness", a)).with_validation(Validation("model", b))
    return VariantResult(v, True, 1)


def test_review_queue_lists_only_disagreements(tmp_path: Path) -> None:
    v, p = VariantKind.VIOLATING, VariantKind.PRESERVING
    results = [
        TaskResult(
            "b:t",
            "h1",
            Determinism.STABLE_PASS,
            3,
            1,
            [queued(v, v, v, 0), queued(v, v, p, 1), queued(p, p, None, 2), queued(v, p, p, 3)],
        )
    ]
    path = tmp_path / "queue" / "b.jsonl"
    assert write_review_queue(results, path) == 2
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["operator"] for r in rows] == ["op1", "op2"]
    assert rows[0]["task_hash"] == "h1" and "b:t" not in path.read_text()
    assert rows[1]["validations"][1] == {"validator": "model", "verdict": None, "evidence": ""}


def test_review_queue_rows_say_why_a_variant_needs_a_human(tmp_path: Path) -> None:
    """A row's reason separates real disagreement from missing evidence (CQ-17)."""
    v, p = VariantKind.VIOLATING, VariantKind.PRESERVING
    model = "model:test-backend:m/review/v1"

    def ruled(kind: VariantKind, witness: Kind, review: Kind, n: int) -> VariantResult:
        var = Variant("t", kind, f"op{n}", "", {"f": str(n)}, {"w": 1})
        var = var.with_validation(Validation(WITNESS_VALIDATOR, witness))
        return VariantResult(var.with_validation(Validation(model, review)), True, 1)

    cases = [
        (ruled(v, v, p, 0), "disagreement"),
        (ruled(v, v, None, 1), "unsure"),  # the model reviewer gave no label
        (ruled(p, None, None, 2), "unsure"),  # neither validator gave a label
        (ruled(v, p, None, 3), "unsure"),
        (ruled(v, None, v, 4), "no deterministic evidence"),  # only the witness gave none
        (ruled(p, None, v, 5), "no deterministic evidence"),
    ]
    agreed = ruled(v, v, v, 6)
    results = [
        TaskResult("b:t", "h1", Determinism.STABLE_PASS, 3, 1, [*(c for c, _ in cases), agreed])
    ]
    path = tmp_path / "queue.jsonl"
    assert write_review_queue(results, path) == len(cases)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [(r["operator"], r["reason"]) for r in rows] == [
        (c.variant.operator, why) for c, why in cases
    ]
    assert all(c.variant.validation_status.value == "disagreed" for c, _ in cases)


def test_dirty_paths_reports_uncommitted_code(tmp_path: Path) -> None:
    assert dirty_paths(cwd=tmp_path) == ["<not a git checkout>"]
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    (tmp_path / "notes.md").write_text("n\n")
    subprocess.run([*git, "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-qm", "c"], cwd=tmp_path, check=True)
    assert dirty_paths(cwd=tmp_path) == []
    (tmp_path / "notes.md").write_text("changed\n")
    assert dirty_paths(cwd=tmp_path) == []  # outside src/, tools/, prereg/
    (tmp_path / "src" / "a.py").write_text("x = 2\n")
    (tmp_path / "src" / "new.py").write_text("y = 1\n")
    assert dirty_paths(cwd=tmp_path) == ["src/a.py", "src/new.py"]
    prov = provenance(AuditConfig(), {"x": 1})
    assert isinstance(prov["git_dirty"], bool) and len(prov["package_fingerprint"]) == 64


@dataclass
class CopyProposer(ModelProposer):
    """A stub proposer: returns the given variants for each task, with no model call."""

    copies: Mapping[str, Sequence[Variant]] = field(default_factory=dict)

    def propose(self, pairs: Sequence[tuple[Task, Sequence[Any]]]) -> dict[str, list[Variant]]:
        return {t.key: list(self.copies.get(t.key, [])) for t, _ in pairs}


def test_a_proposal_identical_to_an_executed_variant_is_not_run_again(tmp_path: Path) -> None:
    """CQ-05: a model proposal byte-identical to a classical mutant of the same kind used
    to be executed, reviewed, and counted a second time under its own operator."""
    task = next(t for t in ToybenchAdapter().load(DEMO) if t.id == "greeting")
    aud = auditor(tmp_path, DEMO / "model_store")
    _, (first,) = aud.run([task])
    classical = next(v for v in first.variants if v.kind is VariantKind.VIOLATING)
    copy = Variant(task.id, classical.kind, "model-violating", classical.diff, classical.files)
    assert copy.id != classical.id and content_key(copy) == content_key(classical)
    aud.proposer = CopyProposer(aud.reviewer.client, copies={task.key: [copy]})
    results, (ev,) = aud.run([task])
    assert [v.id for v in ev.variants] == [v.id for v in first.variants]
    assert copy.id not in ev.executions and copy.id not in ev.witnesses
    rows = ev.to_dict(results[0])["variants"]
    kept = next(r for r in rows if r["id"] == classical.id)
    assert kept["also_proposed_by"] == ["model-violating"]
    assert all("also_proposed_by" not in r for r in rows if r["id"] != classical.id)
    assert duplicate_variants(ev.to_dict(results[0])) == []


def evidence_row(vid: str, kind: str, files: dict[str, str], counted: bool) -> dict[str, Any]:
    return {"id": vid, "kind": kind, "files": files, "counted_in_headline": counted}


def test_duplicate_variants_groups_same_kind_and_files() -> None:
    doc = {
        "variants": [
            evidence_row("a", "violating", {"s.py": "x = 1\n"}, True),
            evidence_row("b", "violating", {"s.py": "x = 2\n"}, True),
            evidence_row("c", "violating", {"s.py": "x = 1\n"}, False),
            evidence_row("d", "preserving", {"s.py": "x = 1\n"}, True),
            evidence_row("e", "violating", {"s.py": "x = 1\n"}, True),
        ]
    }
    assert duplicate_variants(doc) == [["a", "c", "e"]]
    assert duplicate_variants({"variants": doc["variants"][:2]}) == []
    v = Variant("t", VariantKind.VIOLATING, "op", "", {"s.py": "x = 1\n"})
    assert content_key(v) == content_key(Variant("t", v.kind, "other", "d", dict(v.files)))
    assert content_key(v) != content_key(Variant("t", VariantKind.PRESERVING, "op", "", v.files))


def with_env(task: Task, task_id: str, **env: Any) -> Task:
    """A copy of ``task`` under another id, with some environment fields replaced."""
    return replace(task, id=task_id, environment={**task.environment, **env})


SKIPPED = "not scorable, skipped before requirement extraction"


def test_tasks_that_cannot_be_scored_get_no_model_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """NC-06: a reference solution that could not run, or a reference that the grader
    rejects or is flaky on, used to be sent for requirement extraction all the same.
    Such a task is now reported with its determinism and gets no model request."""
    greeting = next(t for t in ToybenchAdapter().load(DEMO) if t.id == "greeting")
    mark = tmp_path / "graded-once"
    tasks = [
        with_env(greeting, "missing-entry", solution_entry="solve-missing.sh"),
        with_env(greeting, "rejected", grader_files={"grade.sh": "exit 1\n"}),
        with_env(
            greeting,
            "accepts-anything",
            solution_entry="solve-missing.sh",
            grader_files={"grade.sh": "exit 0\n"},
        ),
        with_env(
            greeting,
            "flaky",
            grader_files={"grade.sh": f'[ -e "{mark}" ] && exit 1\ntouch "{mark}"\n'},
        ),
    ]
    store = tmp_path / "store"
    results, evidence = auditor(tmp_path, store, disabled=False).run(tasks)
    assert not (store / "requests").exists()
    rows = {r.task_key: r.summary() for r in results}
    reported = {k: (r["determinism"], r["reference_rejected"], r["flaky"]) for k, r in rows.items()}
    assert reported == {
        "demo:missing-entry": ("stable_fail", True, False),
        "demo:rejected": ("stable_fail", True, False),
        # the grader accepts a solution that never ran; the task still cannot be scored
        "demo:accepts-anything": ("stable_fail", True, False),
        "demo:flaky": ("flaky", False, True),
    }
    assert all(r["n_requirements"] == 0 and r["n_variants"] == 0 for r in rows.values())
    assert all(not ev.requirements and not ev.variants and not ev.executions for ev in evidence)
    ref = evidence[0].reference
    assert ref is not None and ref.exit_status == 127
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == len(tasks) and all(x.endswith(f"); {SKIPPED}") for x in lines)
    assert re.fullmatch(
        r"task demo:missing-entry: reference solution failed \(exit 127: bash: \S*"
        r"solve-missing\.sh: No such file or directory\); " + SKIPPED,
        lines[0],
    ), lines[0]
    assert lines[1] == f"task demo:rejected: grader rejects the reference (3 runs); {SKIPPED}"
    assert lines[2].startswith("task demo:accepts-anything: reference solution failed (exit 127")
    assert lines[3] == f"task demo:flaky: grader is flaky on the reference (3 runs); {SKIPPED}"
    # beside a task that can be scored, only that task is sent for extraction
    with pytest.raises(PendingWorkError) as exc:
        auditor(tmp_path, store, disabled=False).run([*tasks, greeting])
    (request,) = (store / "requests").glob("*.json")
    doc = json.loads(request.read_text())
    assert exc.value.hashes == [request.stem] and doc["purpose"] == "requirements"
    assert [item["id"] for item in doc["items"]] == [greeting.key_hash]


def test_solution_failure_names_a_solution_that_could_not_run() -> None:
    missing = Outcome(stderr="starting\nbash: s.sh: No such file or directory\n", exit_status=127)
    assert solution_failure(missing) == "exit 127: bash: s.sh: No such file or directory"
    assert solution_failure(Outcome(exit_status=126)) == "exit 126"
    assert solution_failure(Outcome(exit_status=124, timed_out=True)) == "timed out"
    assert solution_failure(Outcome(timed_out=True, stderr="x" * 300)) == "timed out: " + "x" * 200
    assert all(solution_failure(Outcome(exit_status=s)) is None for s in (0, 1, 2, 125, 128))


def test_requirement_probes_regrade_the_reference_and_decide_its_determinism(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """When the requirements need function-call probes, the reference is graded again
    with them and those runs decide its determinism, as before the stage A check
    existed. A grader that stops passing the reference there leaves it without variants."""
    classify = next(t for t in ToybenchAdapter().load(DEMO) if t.id == "classify")
    counter = tmp_path / "graded"
    grader = (
        "import pathlib, sys\n"
        f"p = pathlib.Path({str(counter)!r})\n"
        "n = int(p.read_text()) if p.exists() else 0\n"
        "p.write_text(str(n + 1))\n"
        "sys.exit(0 if n < 3 else 1)\n"
    )
    task = with_env(classify, classify.id, grader_files={"grade.py": grader})
    results, (ev,) = auditor(tmp_path, DEMO / "model_store").run([task])
    assert counter.read_text() == "6"  # three runs in stage A, three with the probes
    assert results[0].determinism is Determinism.STABLE_FAIL and not ev.variants
    assert ev.requirements and probes_of(ev.requirements)
    assert ev.reference is not None and ev.reference.probes
    assert capsys.readouterr().err == (
        "task demo:classify: grader rejects the reference (3 runs with function-call "
        "probes); not scorable, skipped after requirement extraction\n"
    )


@dataclass
class PendingProposer(ModelProposer):
    """A stub proposer whose request is never answered."""

    def propose(self, pairs: Sequence[tuple[Task, Sequence[Any]]]) -> dict[str, list[Variant]]:
        raise PendingWorkError(["proposal-request"])


@dataclass
class PendingReviewer(ModelReviewer):
    """A stub reviewer whose requests are never answered; it keeps each group it gets."""

    groups: list[list[tuple[Task, Variant]]] = field(default_factory=list)

    def review(self, pairs: Sequence[tuple[Task, Variant]]) -> dict[str, Validation]:
        self.groups.append(list(pairs))
        raise PendingWorkError([f"review-request-{len(self.groups)}"])


def test_pending_proposals_and_reviews_raise_once_after_the_classical_variants(
    tmp_path: Path,
) -> None:
    """The documented resume behavior (CQ-13): unanswered proposal and review requests
    are collected and raised as one PendingWorkError once the classical variants have
    run, and a rerun after the answers arrive is served from the execution cache."""
    task = next(t for t in ToybenchAdapter().load(DEMO) if t.id == "greeting")
    aud = auditor(tmp_path, DEMO / "model_store")
    reviewer = aud.reviewer
    stub = PendingReviewer(reviewer.client)
    aud.reviewer, aud.proposer = stub, PendingProposer(reviewer.client)
    with pytest.raises(PendingWorkError) as exc:
        aud.run([task])
    assert exc.value.hashes == ["proposal-request", "review-request-1"]
    (group,) = stub.groups  # the classical variants: no proposal was executed
    assert group and not {v.operator for _, v in group} & {"model-violating", "model-preserving"}
    assert all([x.validator for x in v.validations] == [WITNESS_VALIDATOR] for _, v in group)
    assert aud.runner.executions == demo.DEMO_CONFIG.k + len(group)
    aud.reviewer, aud.proposer = reviewer, None
    executed = aud.runner.executions
    results, (ev,) = aud.run([task])
    assert [v.id for v in ev.variants] == [v.id for _, v in group]
    # nothing ran again but the confirmation runs of verdicts that raise a flag
    confirmations = sum(len(runs) - 1 for runs in ev.grader_runs.values())
    assert confirmations and aud.runner.executions - executed == confirmations
    assert results[0].scorable and any(vr.counted for vr in results[0].variants)


def test_each_stage_of_the_module_docstring_is_one_auditor_method() -> None:
    """CQ-13: Auditor.run is split into one method per stage that the module docstring
    names, and each method's docstring starts with its stage."""
    named = re.findall(r"^(C2|[A-E])\. [A-Z]", audit.__doc__ or "", flags=re.MULTILINE)
    assert named == ["A", "B", "C", "C2", "D", "E"]
    docs = [inspect.getdoc(f) or "" for _, f in inspect.getmembers(Auditor, inspect.isfunction)]
    assert [sum(d.startswith(f"Stage {s}: ") for d in docs) for s in named] == [1] * len(named)
