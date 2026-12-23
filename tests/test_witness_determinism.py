"""Witnesses are byte-stable: a fresh run and a cached run of a variant give one hash.

An offline replay of the frozen E0 audit (make replay-e0, DECISIONS.md D52) reproduced
every task row and the summary, but some variant rows differed in ``witness_sha256``
alone. The banked audit's last pass took every execution from the execution cache,
which is written with ``sort_keys``, so dicts came back with sorted keys; the replay
ran every execution fresh, where a dict keeps the key order the solution built it in.
The witness quoted such values with ``repr``, so the two texts differed. These tests
run real executions through :class:`~graderproof.run.Runner` with a cache and compare.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from graderproof.adapters.toybench import ToybenchAdapter
from graderproof.core import Task, Variant, VariantKind
from graderproof.run import Runner
from graderproof.sandbox import LocalSandbox
from graderproof.spec import Outcome, Requirement, probe_key, probes_of
from graderproof.validate import witness_hash, witness_validation
from graderproof.variants import unified_diff

PROBE = {"function": "info", "args": [], "kwargs": {}}

#: kind -> (task files, a requirement the reference meets, the variant's solution files).
#: The variant breaks the requirement with a dict built in non-sorted key order: a
#: probe's return value for a module task, the final state for a data task.
CASES: dict[str, tuple[dict[str, str], dict[str, Any], dict[str, str]]] = {
    "module": (
        {"solution/solution.py": 'def info():\n    return {"title": "b", "priority": 1}\n'},
        {"type": "call", "probe": PROBE, "equals": {"priority": 1, "title": "b"}},
        {"solution.py": 'def info():\n    return {"title": "c", "priority": 2}\n'},
    ),
    "data": (
        {
            "solution/state.json": '{"title": "b", "priority": 1}\n',
            "support/run_solution.sh": 'mkdir -p .gp\ncp "$GP_SOLUTION_DIR/state.json" .gp/\n',
        },
        {"type": "state_equals", "pointer": "", "equals": {"priority": 1, "title": "b"}},
        {"state.json": '{"title": "c", "priority": 2}\n'},
    ),
}


def toybench_task(root: Path, kind: str, files: Mapping[str, str]) -> Task:
    """One trusted local toybench task of ``kind`` whose grader accepts anything."""
    d = root / "bench" / kind
    common = {
        "task.toml": f'id = "{kind}"\nkind = "{kind}"\n[grader]\nentry = "grade.sh"\n',
        "instruction.md": "Return the task.\n",
        "grader/grade.sh": "true\n",
    }
    for rel, text in {**common, **files}.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    return ToybenchAdapter().load_one(d, benchmark="bench")


def broken_value(outcome: Outcome, kind: str) -> Any:
    """The value the variant breaks the requirement with."""
    return outcome.probes[probe_key(PROBE)]["value"] if kind == "module" else outcome.state


@pytest.mark.parametrize("kind", sorted(CASES))
def test_a_cached_run_gives_the_witness_of_a_fresh_run(tmp_path: Path, kind: str) -> None:
    files, check, broken = CASES[kind]
    task = toybench_task(tmp_path, kind, files)
    req = Requirement("R1", "info names the task", (check,))
    diff = unified_diff(task.reference_solution, broken)
    variant = Variant(task.id, VariantKind.VIOLATING, "op", diff, broken)
    runner = Runner(ToybenchAdapter(), LocalSandbox(), cache_dir=tmp_path / "cache")
    probes = probes_of([req])
    reference = runner.execute(task, task.reference_solution, probes).outcome
    fresh = runner.execute(task, variant.files, probes, variant_id=variant.id).outcome
    cached = runner.execute(task, variant.files, probes, variant_id=variant.id).outcome
    assert runner.executions == 2 and runner.cache_hits == 1
    # The premise: one value, in the solution's key order and in sorted order.
    got_fresh, got_cached = broken_value(fresh, kind), broken_value(cached, kind)
    assert got_fresh == got_cached == {"title": "c", "priority": 2}
    assert list(got_fresh) == ["title", "priority"] and list(got_cached) == ["priority", "title"]
    v_fresh, w_fresh = witness_validation(variant, [req], reference, fresh)
    v_cached, w_cached = witness_validation(variant, [req], reference, cached)
    assert v_fresh.verdict is v_cached.verdict is VariantKind.VIOLATING
    assert w_fresh == w_cached and witness_hash(w_fresh) == witness_hash(w_cached)
    assert v_fresh.evidence == v_cached.evidence
    assert v_fresh.evidence.endswith("{'priority': 2, 'title': 'c'}"), v_fresh.evidence
