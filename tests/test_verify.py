"""Tests for tools/verify.py (`make verify`, NC-02): recompute headline numbers offline."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import verify

from graderproof.stats import proportion

REPO = Path(__file__).resolve().parent.parent
T1, T2, T3 = "1" * 64, "2" * 64, "3" * 64


def test_same_is_json_equality_with_a_float_tolerance() -> None:
    assert verify.same({"a": [1, 0.1 + 0.2, None]}, {"a": [1, 0.3, None]})
    assert not verify.same(True, 1)
    assert not verify.same(1, True)
    assert not verify.same(None, 0)
    assert not verify.same([1, 2], [1, 2, 3])
    assert not verify.same({"a": 1}, {"a": 1, "b": 2})
    assert not verify.same(0.3, 0.30001)
    assert not verify.same("0.3", 0.3)
    assert verify.differing_keys({"a": 1, "p": 1}, {"a": 1, "p": 2}, ignore=("p",)) == []
    assert verify.differing_keys({"a": 1, "b": 2}, {"a": 2, "c": 3}) == ["a", "b", "c"]


def variant(task: str, kind: str, passed: bool | None, verdicts: list[Any]) -> dict[str, Any]:
    """A variants.jsonl row; one validator per verdict, named v0, v1, ..."""
    return {
        "task_hash": task,
        "kind": kind,
        "counted_in_headline": passed is not None,
        "grader_passed": passed,
        "validations": [{"validator": f"v{i}", "verdict": v} for i, v in enumerate(verdicts)],
    }


def audit_dir(tmp_path: Path) -> Path:
    """Three tasks (two scorable, one flaky) with a summary that matches the rows."""
    adir = tmp_path / "artifacts" / "audit" / "bench"
    adir.mkdir(parents=True)
    tasks = [
        {
            "task_hash": T1,
            "determinism": "stable_pass",
            "false_accept": True,
            "mutation_score": 0.5,
        },
        {
            "task_hash": T2,
            "determinism": "stable_pass",
            "false_reject": True,
            "mutation_score": 1.0,
        },
        {"task_hash": T3, "determinism": "flaky", "mutation_score": None},
    ]
    variants = [
        variant(T1, "violating", True, ["violating", "violating"]),  # survives; validators agree
        variant(T1, "violating", False, ["violating", "preserving"]),  # killed; they disagree
        variant(T1, "preserving", True, ["preserving", None]),  # one unsure verdict
        variant(T1, "violating", None, ["violating"]),  # excluded: no stable verdict
        variant(T2, "violating", False, ["violating"]),
        variant(T2, "preserving", False, ["preserving"]),  # wrongly rejected
        variant(T3, "violating", True, ["violating"]),  # flaky task: never a flag
    ]
    seed, reps = 11, 1000
    fa = proportion([True, False], seed, reps)
    fr = proportion([False, True], seed + 1, reps)
    assert fa is not None and fr is not None
    aggregate = {
        "n_tasks": 3,
        "n_scorable": 2,
        "n_flaky": 1,
        "n_reference_rejected": 0,
        "false_accept_task_rate": fa.to_dict(),
        "false_reject_task_rate": fr.to_dict(),
        "mean_mutation_score": 0.75,
        "agreement_rate": 0.5,
        "n_headline_variants": 6,
        "n_excluded_variants": 1,
        "n_unsure_variants": 1,
    }
    summary = {
        "bootstrap": {"seed": seed, "B": reps, "alpha": 0.05},
        "aggregate": aggregate,
        "e1": {"false_accept_task_rate": fa.to_dict()},
        "e2": {"false_reject_task_rate": fr.to_dict()},
    }
    (adir / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    (adir / "variants.jsonl").write_text("".join(json.dumps(v) + "\n" for v in variants))
    (adir / "summary.json").write_text(json.dumps(summary))
    return adir


def edit_summary(adir: Path, path: tuple[str, ...], value: Any) -> None:
    doc = json.loads((adir / "summary.json").read_text())
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    (adir / "summary.json").write_text(json.dumps(doc))


def test_aggregate_recomputed_from_rows_matches(tmp_path: Path) -> None:
    adir = audit_dir(tmp_path)
    check = verify.check_aggregate(tmp_path, adir)
    assert check.ok, check.evidence
    assert check.name == "aggregate artifacts/audit/bench"
    assert "3 task rows and 7 variant rows" in check.evidence


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("aggregate", "n_headline_variants"), 7, "n_headline_variants"),
        (("aggregate", "mean_mutation_score"), 0.7, "mean_mutation_score"),
        (("aggregate", "agreement_rate"), 1.0, "agreement_rate"),
        (("aggregate", "false_accept_task_rate", "ci"), [0.0, 0.5], "false_accept_task_rate"),
        (("e2", "false_reject_task_rate", "point"), 0.0, "e2.false_reject_task_rate"),
        (("bootstrap", "B"), 10, "B=10"),
    ],
)
def test_aggregate_check_fails_on_an_edited_summary(
    tmp_path: Path, path: tuple[str, ...], value: Any, message: str
) -> None:
    adir = audit_dir(tmp_path)
    edit_summary(adir, path, value)
    check = verify.check_aggregate(tmp_path, adir)
    assert not check.ok
    assert message in check.evidence


def test_aggregate_check_fails_when_task_rows_contradict_the_variants(tmp_path: Path) -> None:
    adir = audit_dir(tmp_path)
    rows = [json.loads(x) for x in (adir / "tasks.jsonl").read_text().splitlines()]
    rows[1]["false_accept"] = True
    (adir / "tasks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    check = verify.check_aggregate(tmp_path, adir)
    assert not check.ok and "false_accept" in check.evidence
    rows[1].pop("false_accept")
    rows[0]["mutation_score"] = 0.25
    (adir / "tasks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    check = verify.check_aggregate(tmp_path, adir)
    assert not check.ok and "mutation_score" in check.evidence


def e0_copy(tmp_path: Path) -> Path:
    """The banked E0 inputs and outputs that e0-score reads and writes, in a fresh tree."""
    root = tmp_path / "repo"
    for rel in (
        "artifacts/e0/tasks.jsonl",
        "artifacts/e0/adjudication.json",
        "artifacts/e0/results.json",
        "toybench/labels.json",
        "toybench/labels.sha256",
    ):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, root / rel)
    return root


def test_e0_results_check_detects_an_edited_result(tmp_path: Path) -> None:
    root = e0_copy(tmp_path)
    out = tmp_path / "out"
    check = verify.check_e0_results(root, out)
    assert check.ok, check.evidence
    doc = json.loads((root / "artifacts/e0/results.json").read_text())
    doc["recall"]["point"] = 1.0
    doc["provenance"] = {"git_sha": "elsewhere"}
    (root / "artifacts/e0/results.json").write_text(json.dumps(doc))
    check = verify.check_e0_results(root, out)
    assert not check.ok
    assert "['recall']" in check.evidence


def test_e0_results_check_reports_a_failing_rescore(tmp_path: Path) -> None:
    root = e0_copy(tmp_path)
    (root / "toybench/labels.sha256").write_text("0" * 64 + "\n")
    check = verify.check_e0_results(root, tmp_path / "out")
    assert not check.ok
    assert "labels do not match" in check.evidence
    tables = verify.check_e0_tables(root, tmp_path / "missing")
    assert not tables.ok and "recomputed results" in tables.evidence


def test_verify_passes_on_the_banked_artifacts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert verify.main(["--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out.splitlines()
    names = [line.split()[1] for line in out[:-1]]
    assert names[:4] == ["e0-results", "e0-tables", "e1-tables", "e0-duplicates"]
    assert "freshness" in names
    assert any(n == "aggregate" for n in names)
    assert all(" OK " in line for line in out[:-1]), out
    assert out[-1] == f"verify: PASS ({len(out) - 1} checks)"
    assert (tmp_path / "e0-results.json").is_file()
    assert (tmp_path / "e0-tables.json").is_file()


def test_make_verify_runs_this_tool_offline() -> None:
    text = (REPO / "Makefile").read_text()
    assert "\nverify: ## " in text
    assert "\t@GRADERPROOF_NO_MODEL_CALLS=1 $(PY) tools/verify.py\n" in text


def test_e0_duplicates_check_fails_on_an_edited_report(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    script = repo / "tools" / "e0_duplicates.py"
    script.write_text("import sys\nprint('e0-duplicates: differs', file=sys.stderr)\nsys.exit(1)\n")
    check = verify.check_e0_duplicates(repo)
    assert not check.ok and check.name == "e0-duplicates" and "differs" in check.evidence
