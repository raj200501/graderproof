"""tools/e0_duplicates.py: duplicate copies in E0 evidence and their effect (D54)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import e0_duplicates as dup
import pytest

REPO = Path(__file__).resolve().parent.parent


def row(
    vid: str, op: str, kind: str, files: dict[str, str], counted: bool, passed: bool | None
) -> dict[str, Any]:
    return {
        "id": vid,
        "operator": op,
        "kind": kind,
        "files": files,
        "counted_in_headline": counted,
        "grader_passed": passed,
    }


def make_e0(tmp_path: Path) -> Path:
    """A banked E0 directory with one task holding a classical and a model copy."""
    e0 = tmp_path / "e0"
    (e0 / "evidence").mkdir(parents=True)
    variants = [
        row("a", "py-compare", "violating", {"s.py": "x <= 1"}, True, True),
        row("b", "py-constant", "violating", {"s.py": "x = 2"}, True, False),
        row("c", "model-violating", "violating", {"s.py": "x <= 1"}, True, True),
        row("d", "format", "preserving", {"s.py": "x  = 1"}, True, True),
    ]
    other = [row("e", "py-constant", "violating", {"t.py": "y = 0"}, True, False)]
    docs = {
        "t1": {"task": "tasks:t1", "determinism": "stable_pass", "variants": variants},
        "t2": {"task": "tasks:t2", "determinism": "stable_pass", "variants": other},
    }
    for name, doc in docs.items():
        (e0 / "evidence" / f"{name}.json").write_text(json.dumps(doc))
    tasks = [
        {
            "task": "tasks:t1",
            "determinism": "stable_pass",
            "mutation_score": 1 / 3,
            "false_accept": True,
            "false_reject": False,
        },
        {
            "task": "tasks:t2",
            "determinism": "stable_pass",
            "mutation_score": 1.0,
            "false_accept": False,
            "false_reject": False,
        },
    ]
    (e0 / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    summary = {"aggregate": {"n_headline_variants": 5, "mean_mutation_score": (1 / 3 + 1.0) / 2}}
    (e0 / "summary.json").write_text(json.dumps(summary))
    return e0


def test_finds_the_copy_and_recomputes_the_effect(tmp_path: Path) -> None:
    report = dup.compute(make_e0(tmp_path))
    assert report["n_evidence_files"] == 2 and report["n_groups"] == 1
    assert report["n_later_copies_counted"] == 1
    (group,) = report["groups"]
    assert group["task"] == "tasks:t1" and group["kind"] == "violating"
    assert [(c["variant_id"], c["kept"]) for c in group["copies"]] == [("a", True), ("c", False)]
    (task,) = report["tasks"]
    assert task["banked"]["mutation_score"] == pytest.approx(1 / 3)
    assert task["without_later_copies"]["mutation_score"] == pytest.approx(1 / 2)
    assert task["without_later_copies"]["false_accept"] is True
    assert report["n_tasks_with_changed_flags"] == 0
    agg = report["aggregate"]
    assert agg["n_headline_variants"] == {"banked": 5, "without_later_copies": 4}
    assert agg["mean_mutation_score"]["without_later_copies"] == pytest.approx((1 / 2 + 1.0) / 2)


def test_a_banked_value_that_does_not_follow_from_the_evidence_fails(tmp_path: Path) -> None:
    e0 = make_e0(tmp_path)
    rows = [json.loads(x) for x in (e0 / "tasks.jsonl").read_text().splitlines()]
    rows[0]["mutation_score"] = 0.5
    (e0 / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in rows))
    with pytest.raises(ValueError, match="mutation_score"):
        dup.compute(e0)


def test_check_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    e0 = make_e0(tmp_path)
    out = tmp_path / "duplicates.json"
    assert dup.main(["--e0", str(e0), "--out", str(out), "--check"]) == 1
    assert dup.main(["--e0", str(e0), "--out", str(out)]) == 0
    assert dup.main(["--e0", str(e0), "--out", str(out), "--check"]) == 0
    out.write_text(out.read_text().replace('"n_groups": 1', '"n_groups": 2'))
    assert dup.main(["--e0", str(e0), "--out", str(out), "--check"]) == 1
    assert "differs" in capsys.readouterr().err


def test_banked_report_is_current() -> None:
    banked = REPO / "artifacts" / "e0" / "duplicates.json"
    assert banked.is_file(), "run tools/e0_duplicates.py to bank artifacts/e0/duplicates.json"
    fresh = json.dumps(dup.compute(REPO / "artifacts" / "e0"), indent=2, sort_keys=True) + "\n"
    assert banked.read_text(encoding="utf-8") == fresh


def test_the_banked_mean_is_compared_within_a_float_tolerance(tmp_path: Path) -> None:
    e0 = make_e0(tmp_path)
    summary = json.loads((e0 / "summary.json").read_text())
    summary["aggregate"]["mean_mutation_score"] += 1e-16  # another Python's summation
    (e0 / "summary.json").write_text(json.dumps(summary))
    assert dup.compute(e0)["n_groups"] == 1
    summary["aggregate"]["mean_mutation_score"] += 1e-9
    (e0 / "summary.json").write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="mean mutation score"):
        dup.compute(e0)


def test_mean_is_correctly_rounded() -> None:
    values = [0.1] * 10
    assert dup.mean(values) == 0.1  # a plain left-to-right sum gives 0.09999999999999999
    assert dup.mean([]) is None
    assert dup.same_float(None, None) and not dup.same_float(None, 0.0)
