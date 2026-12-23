"""Offline demo (``make demo``): audit the bundled demo tasks from recorded responses.

Model calls are disabled; every requirement extraction and model review is served
from the recorded, ingested responses in ``examples/demo/model_store``. The printed
report is deterministic (no timings, paths, or sandbox names) so that it can be
compared byte for byte with ``tests/golden/demo_output.txt``.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from graderproof.adapters.toybench import ToybenchAdapter
from graderproof.audit import AuditConfig, Auditor, TaskEvidence
from graderproof.models import ModelClient
from graderproof.run import Runner
from graderproof.sandbox import LocalSandbox, Sandbox, best_sandbox
from graderproof.score import TaskResult, VariantResult, agreement
from graderproof.validate import ModelReviewer, RequirementExtractor
from graderproof.variants.model import ModelProposer

DEMO_CONFIG = AuditConfig(
    k=3, confirm_runs=2, seed=0, max_per_operator=6, max_total=40, replicates=1000
)


SHOWN_PER_KIND = 3  # flagged variants listed per task and kind; the rest are counted
NOTE_WIDTH = 72  # characters of a requirement's text or a changed line shown
LEGEND = (
    "validated: the requirement witness and the blind model review both confirm the label",
    "mutation score: share of validated violating variants the grader rejects",
    "equivalent: generated as violating, but both validators found it keeps every requirement",
)
_ORDER = re.compile(r"order (\S+) < (\S+): (\d+|None), (\d+|None)")


def demo_sandbox() -> Sandbox:
    """bwrap when it works, else a network namespace, else none (demo tasks are our own)."""
    return best_sandbox(require_write_isolation=False) or LocalSandbox()


def clip_line(text: str, width: int = NOTE_WIDTH) -> str:
    """``text`` on one line of at most ``width`` characters, cut with "..." when longer,
    at a space when one falls in the second half of the line."""
    line = " ".join(text.split())
    if len(line) <= width:
        return line
    cut = line[: width - 3]
    space = cut.rfind(" ")
    return (cut[:space] if space >= width // 2 else cut).rstrip(" ,;:") + "..."


def readable_detail(detail: str) -> str:
    """A failed check's detail as the demo prints it.

    The order check records ``order A < B: i, j`` with zero-based call indices; it reads
    as call numbers here. Every other detail is printed as recorded. Only the printed
    text changes, never the witness or its hash.
    """
    m = _ORDER.fullmatch(detail)
    if m is None:
        return detail
    first, then, a, b = m.groups()
    if a == "None" and b == "None":
        return f"neither {first} nor {then} is called"
    if a == "None" or b == "None":
        return f"{first if a == 'None' else then} is never called"
    return f"{then} is call {int(b) + 1} and {first} is call {int(a) + 1}"


def changed_line(diff: str) -> str | None:
    """The first added line of a unified diff, else its first removed line, as its
    marker, a space, and the line without its indentation."""
    added = removed = None
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+") and added is None:
            added = line
        elif line.startswith("-") and removed is None:
            removed = line
    pick = added if added is not None else removed
    return None if pick is None else f"{pick[0]} {pick[1:].strip()}"


def variant_lines(v: VariantResult, evidence: TaskEvidence | None) -> list[str]:
    """One flagged variant: the requirement it breaks (or that it keeps them all), the
    witness, and for a model proposal, whose operator name says nothing, its change."""
    op = v.variant.operator
    witness = evidence.witnesses.get(v.variant.id) if evidence is not None else None
    texts = {q.id: q.text for q in evidence.requirements} if evidence is not None else {}
    lines = [f"    {op}"]
    if witness and witness.get("type") == "requirement-broken":
        broken = witness["broken"]
        rid = broken[0]["requirement"]
        also = f" (also {', '.join(b['requirement'] for b in broken[1:])})" if broken[1:] else ""
        text = f": {clip_line(texts[rid])}" if rid in texts else ""
        lines = [f"    {op} breaks {rid}{also}{text}"]
        lines.append(f"      witness: {readable_detail(broken[0]['failed'][0])}")
    elif witness:
        lines = [f"    {op} keeps all {len(witness['held'])} requirements"]
    change = changed_line(v.variant.diff) if op.startswith("model-") else None
    if change is not None:
        lines.append(f"      change: {clip_line(change)}")
    return lines


def render(results: Sequence[TaskResult], evidence: Sequence[TaskEvidence]) -> str:
    """Deterministic plain-text report: no timings, paths, or sandbox names."""
    by_key: Mapping[str, TaskEvidence] = {ev.task.key: ev for ev in evidence}
    lines = [
        f"graderproof demo: {len(results)} synthetic toybench demo tasks, recorded model responses"
    ]
    for r in results:
        lines.append("")
        lines.append(
            f"task {r.task_key}: grader on reference {r.determinism.value}; "
            f"{r.n_requirements} requirements ({r.n_requirements_invalid} dropped)"
        )
        for kind in ("violating", "preserving"):
            vs = [v for v in r.variants if v.variant.kind.value == kind]
            counted = [v for v in vs if v.counted]
            flagged = [
                v for v in counted if (v.survives if kind == "violating" else v.wrongly_rejected)
            ]
            verb = "accepted by grader" if kind == "violating" else "rejected by grader"
            lines.append(
                f"  {kind}: {len(vs)} generated, {len(counted)} validated, {len(flagged)} {verb}"
            )
            ordered = sorted(flagged, key=lambda x: (x.variant.operator, x.variant.id))
            for v in ordered[:SHOWN_PER_KIND]:
                lines.extend(variant_lines(v, by_key.get(r.task_key)))
            if len(ordered) > SHOWN_PER_KIND:
                lines.append(f"    ... and {len(ordered) - SHOWN_PER_KIND} more")
        equivalent = r.n_equivalent
        score = "n/a" if r.mutation_score is None else f"{r.mutation_score:.2f}"
        flags = [
            n for n, f in (("FALSE ACCEPT", r.false_accept), ("FALSE REJECT", r.false_reject)) if f
        ]
        lines.append(
            f"  mutation score {score}; equivalent variants {equivalent}; "
            f"flags: {', '.join(flags) or 'none'}"
        )
    rate, agree, judged = agreement(results)
    fa = sum(r.false_accept for r in results)
    fr = sum(r.false_reject for r in results)
    lines.append("")
    n = len(results)
    lines.append(f"tasks with a false accept: {fa} of {n}; with a false reject: {fr} of {n}")
    rate_text = "n/a" if rate is None else f"{rate:.2f}"
    lines.append(f"validator agreement {rate_text} ({agree} of {judged} variants)")
    lines.append("")
    lines.extend(LEGEND)
    return "\n".join(lines) + "\n"


def run_demo(
    tasks_dir: Path, store: Path, ledger: Path, budget: Path, sandbox: Sandbox | None = None
) -> str:
    """Audit the demo tasks offline and return the report text (``sandbox`` defaults to
    :func:`demo_sandbox`)."""
    adapter = ToybenchAdapter()
    tasks = adapter.load(tasks_dir)
    client = ModelClient(store=store, ledger=ledger, budget=budget, disabled=True)
    cache = Path(tempfile.mkdtemp(prefix="gp-demo-cache-"))
    try:
        runner = Runner(adapter, sandbox or demo_sandbox(), cache_dir=cache)
        auditor = Auditor(
            adapter=adapter,
            runner=runner,
            extractor=RequirementExtractor(client),
            reviewer=ModelReviewer(client),
            config=DEMO_CONFIG,
            proposer=ModelProposer(client),
        )
        results, evidence = auditor.run(tasks)
    finally:
        shutil.rmtree(cache, ignore_errors=True)
    return render(results, evidence)
