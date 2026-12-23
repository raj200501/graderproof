#!/usr/bin/env python3
"""Byte-identical variant copies in the banked E0 evidence, and their effect (DECISIONS.md D54).

Before D54 an audit could execute and count one solution twice, when a classical operator
and a model proposal produced the same files with the same label. Audits now skip the
repeat and keep the earlier copy (classical variants run first). This script finds the
repeats in ``artifacts/e0/evidence/*.json`` with ``graderproof.audit.duplicate_variants``
and recomputes what E0 would have reported with only the first copy of each group, the
one a current audit keeps (evidence rows are in run order):

- ``n_later_copies_counted``: copies after the first that counted in the headline;
- ``groups``: per group, the task, the kind, and per copy its variant id, operator,
  whether it counted in the headline, and its grader verdict;
- ``tasks``: per scorable task with a group, the banked mutation score, false-accept flag,
  and false-reject flag, and the same three with the later copies dropped;
- ``aggregate``: the banked headline variant count and mean mutation score
  (``artifacts/e0/summary.json``) and both recomputed with the later copies dropped.

Each banked value is first recomputed from the evidence and must equal the banked task
row and summary (the banked mean within 1e-12), so the definitions here match
``graderproof.score``. Means use ``math.fsum``, so the file is the same on every Python
version. Writes
``artifacts/e0/duplicates.json``; ``--check`` recomputes it and exits 1 when the banked
file differs.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from graderproof.audit import duplicate_variants

SCHEMA = "graderproof.e0_duplicates/1"
OUT = Path("artifacts/e0/duplicates.json")
METHOD = {
    "duplicate": "same task, kind, and files (graderproof.audit.duplicate_variants)",
    "kept": "the first copy in evidence order, as a current audit keeps it (D54)",
    "counted": "counted_in_headline in the evidence row",
    "scorable": 'determinism == "stable_pass"',
}


def mean(values: Sequence[float]) -> float | None:
    """Mean with ``math.fsum``, correctly rounded on every Python version.

    Python 3.12 changed ``sum`` over floats to compensated summation, so a plain ``sum``
    can differ in the last bit between the 3.11 and 3.12 CI jobs.
    """
    return math.fsum(values) / len(values) if values else None


def same_float(a: float | None, b: float | None) -> bool:
    """Equal, or both floats within 1e-12 (the tolerance ``make verify`` uses)."""
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=0.0, abs_tol=1e-12)


def counted(rows: Sequence[Mapping[str, Any]], kind: str) -> list[Mapping[str, Any]]:
    """Counted rows of one kind."""
    return [r for r in rows if r.get("counted_in_headline") is True and r.get("kind") == kind]


def task_outcome(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Mutation score and flags of a scorable task, as ``graderproof.score`` defines them."""
    violating = counted(rows, "violating")
    score = (
        sum(1 for r in violating if r.get("grader_passed") is False) / len(violating)
        if violating
        else None
    )
    return {
        "mutation_score": score,
        "false_accept": any(r.get("grader_passed") is True for r in violating),
        "false_reject": any(r.get("grader_passed") is False for r in counted(rows, "preserving")),
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """JSON-lines rows."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def compute(e0: Path) -> dict[str, Any]:
    """The duplicates report for the banked E0 directory ``e0``.

    Raises ``ValueError`` when a recomputed banked value differs from the banked one.
    """
    summary = json.loads((e0 / "summary.json").read_text(encoding="utf-8"))
    banked_tasks = {row["task"]: row for row in read_jsonl(e0 / "tasks.jsonl")}
    groups: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    n_dropped_counted = 0
    new_scores: dict[str, float | None] = {}
    n_files = 0
    for path in sorted((e0 / "evidence").glob("*.json")):
        n_files += 1
        doc = json.loads(path.read_text(encoding="utf-8"))
        found = duplicate_variants(doc)
        if not found:
            continue
        rows = {str(r["id"]): r for r in doc["variants"]}
        task = str(doc["task"])
        dropped = {i for ids in found for i in ids[1:]}
        n_dropped_counted += sum(1 for i in dropped if rows[i].get("counted_in_headline") is True)
        for ids in found:
            groups.append(
                {
                    "task": task,
                    "kind": rows[ids[0]]["kind"],
                    "copies": [
                        {
                            "variant_id": i,
                            "operator": rows[i]["operator"],
                            "counted_in_headline": rows[i].get("counted_in_headline") is True,
                            "grader_passed": rows[i].get("grader_passed"),
                            "kept": i == ids[0],
                        }
                        for i in ids
                    ],
                }
            )
        if doc.get("determinism") != "stable_pass":
            continue
        before = task_outcome(doc["variants"])
        banked = banked_tasks[task]
        for field, value in before.items():
            if banked.get(field) != value:
                raise ValueError(
                    f"{task}: recomputed {field} {value!r} != banked {banked.get(field)!r}"
                )
        after = task_outcome([r for r in doc["variants"] if str(r["id"]) not in dropped])
        new_scores[task] = after["mutation_score"]
        tasks.append({"task": task, "banked": before, "without_later_copies": after})

    aggregate = summary["aggregate"]
    scorable = [t for t in banked_tasks.values() if t.get("determinism") == "stable_pass"]
    scores = [t["mutation_score"] for t in scorable if t.get("mutation_score") is not None]
    banked_mean = mean(scores)
    if not same_float(banked_mean, aggregate["mean_mutation_score"]):
        raise ValueError(
            f"recomputed mean mutation score {banked_mean!r} != banked "
            f"{aggregate['mean_mutation_score']!r}"
        )
    redone = [new_scores.get(t["task"], t.get("mutation_score")) for t in scorable]
    kept_scores = [s for s in redone if s is not None]
    return {
        "schema": SCHEMA,
        "method": METHOD,
        "n_evidence_files": n_files,
        "n_groups": len(groups),
        "n_later_copies_counted": n_dropped_counted,
        "groups": groups,
        "tasks": tasks,
        "n_tasks_with_changed_flags": sum(
            1
            for t in tasks
            if (t["banked"]["false_accept"], t["banked"]["false_reject"])
            != (
                t["without_later_copies"]["false_accept"],
                t["without_later_copies"]["false_reject"],
            )
        ),
        "aggregate": {
            "n_headline_variants": {
                "banked": aggregate["n_headline_variants"],
                "without_later_copies": aggregate["n_headline_variants"] - n_dropped_counted,
            },
            "mean_mutation_score": {
                "banked": aggregate["mean_mutation_score"],
                "without_later_copies": (mean(kept_scores)),
            },
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Command line; returns 0 on success and 1 on a mismatch."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--e0", type=Path, default=Path("artifacts/e0"), help="banked E0 directory")
    ap.add_argument("--out", type=Path, default=OUT, help="where to write the report")
    ap.add_argument("--check", action="store_true", help="fail if the banked file differs")
    args = ap.parse_args(argv)
    try:
        report = compute(args.e0)
    except (OSError, ValueError, KeyError) as exc:
        print(f"e0-duplicates: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.check:
        banked = args.out.read_text(encoding="utf-8") if args.out.is_file() else ""
        if banked != text:
            print(f"e0-duplicates: {args.out} differs from a fresh computation", file=sys.stderr)
            return 1
        print(f"e0-duplicates: {args.out} is current")
        return 0
    args.out.write_text(text, encoding="utf-8")
    print(f"e0-duplicates: wrote {args.out} ({report['n_groups']} groups)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
