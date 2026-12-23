"""The audit pipeline: from tasks to validated, scored variants and banked artifacts.

Stages, each over every task so model calls can be batched, and each one method of
:class:`Auditor`:

A. Reference: grade the unmodified reference ``k`` times (determinism pre-check) before
   any model request. A task whose reference solution could not run on the first run
   (exit 126 or 127, or a timeout), or whose grader rejects the reference or is flaky on
   it, is not scorable: it is reported with its determinism, gets no requirements,
   variants, or model requests, and one line on stderr says why.
B. Requirements: extract requirements from the task text and the first reference
   outcome (model, via the client wrapper) for the remaining tasks.
C. Classical variants: keep requirements that hold on every reference run (when they
   need function-call probes, the reference is graded ``k`` more times with them, and
   those runs decide its determinism); generate classical variants; execute each
   variant once; validate it deterministically (witness).
C2. Proposals: ask the model for requirement-targeted and equivalent variants
   (optional), then execute and witness-validate them the same way. A proposal with the
   kind and files of a variant already executed is skipped and recorded on that variant.
D. Review: review every variant with the model validator.
E. Scoring: combine validations; re-run the grader on variants that would raise a flag
   so only stable verdicts count; score.

If any model request is unanswered, :class:`~graderproof.models.PendingWorkError` is
raised after all independent work is done: at once for requirement extraction, which
every later stage needs, and otherwise after the classical variants ran, listing every
unanswered proposal and review request. Rerunning after the responses are ingested
resumes from the execution cache.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from graderproof import __version__
from graderproof.adapters import Adapter, Execution
from graderproof.core import (
    Determinism,
    Task,
    Validation,
    ValidationStatus,
    Variant,
    VariantKind,
    canonical_json,
    sha256_text,
)
from graderproof.models import PendingWorkError, utc_now
from graderproof.run import Runner, package_fingerprint
from graderproof.score import TaskResult, VariantResult, aggregate, operator_counts, variant_record
from graderproof.spec import Outcome, Requirement, probes_of
from graderproof.validate import (
    ModelReviewer,
    RequirementExtractor,
    valid_requirements,
    witness_hash,
    witness_validation,
)
from graderproof.variants import Context, Generator
from graderproof.variants import preserving as pres
from graderproof.variants import violating as viol
from graderproof.variants.model import ModelProposer


@dataclass(frozen=True)
class AuditConfig:
    """Frozen audit parameters (recorded in every artifact)."""

    k: int = 3
    confirm_runs: int = 2
    seed: int = 0
    max_per_operator: int = 6
    max_total: int = 40
    replicates: int = 2000

    def to_dict(self) -> dict[str, Any]:
        """Plain-JSON representation."""
        return dict(self.__dict__)


@dataclass
class TaskEvidence:
    """Full evidence for one task (private for unpatched third-party tasks)."""

    task: Task
    requirements: list[Requirement] = field(default_factory=list)
    invalid_requirements: list[Requirement] = field(default_factory=list)
    reference: Outcome | None = None
    variants: list[Variant] = field(default_factory=list)
    executions: dict[str, Execution] = field(default_factory=dict)
    witnesses: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    grader_runs: dict[str, list[bool]] = field(default_factory=dict)
    also_proposed_by: dict[str, list[str]] = field(default_factory=dict)
    """Operators whose proposal had the kind and files of an executed variant, by that
    variant's id; such a proposal is not executed or counted again."""

    def to_dict(self, result: TaskResult) -> dict[str, Any]:
        """Plain-JSON evidence document.

        A variant row carries ``also_proposed_by`` only when another operator proposed
        the same kind and files.
        """
        rows = []
        for vr in result.variants:
            v = vr.variant
            row = {
                **v.to_dict(),
                "witness": self.witnesses.get(v.id),
                "grader_runs": self.grader_runs.get(v.id, []),
                "grader_passed": vr.grader_passed,
                "counted_in_headline": vr.counted,
            }
            if v.id in self.also_proposed_by:
                row["also_proposed_by"] = self.also_proposed_by[v.id]
            rows.append(row)
        return {
            "schema": "graderproof.evidence/1",
            "task": self.task.key,
            "task_hash": self.task.key_hash,
            "determinism": result.determinism.value,
            "requirements": [r.to_dict() for r in self.requirements],
            "invalid_requirements": [r.to_dict() for r in self.invalid_requirements],
            "reference_outcome": None if self.reference is None else self.reference.to_dict(),
            "variants": rows,
        }


def _content_key(kind: str, files: Mapping[str, Any]) -> str:
    return sha256_text(canonical_json({"kind": kind, "files": dict(files)}))


def content_key(variant: Variant) -> str:
    """SHA-256 over a variant's kind and files, without its operator.

    Equal keys mean byte-identical solutions with the same label. :attr:`Variant.id`
    also covers the operator, so two operators that propose the same edit have two ids
    but one content key.
    """
    return _content_key(variant.kind.value, variant.files)


def duplicate_variants(evidence: Mapping[str, Any]) -> list[list[str]]:
    """Variant ids of an evidence document that share a kind and files, one list per group.

    Audits before duplicates were skipped could execute and count one solution twice,
    under a classical and a model operator; this finds such pairs in banked evidence.
    """
    groups: dict[str, list[str]] = {}
    for row in evidence.get("variants", []):
        key = _content_key(str(row["kind"]), row["files"])
        groups.setdefault(key, []).append(str(row["id"]))
    return [ids for ids in groups.values() if len(ids) > 1]


def context_for(task: Task, reference: Outcome, languages: Mapping[str, str]) -> Context:
    """What variant operators may know about the task's reference outcome."""
    initial = task.environment.get("workspace_files", {})
    outputs = sorted(p for p, t in reference.files.items() if initial.get(p) != t)
    json_outputs = [p for p in outputs if pres.json_like(reference.files[p])]
    return Context(
        languages=languages,
        entry=str(task.environment.get("solution_entry", "")),
        outputs=outputs,
        json_outputs=json_outputs,
        stdout_json=pres.json_like(reference.stdout.strip()),
        stdout_nonempty=bool(reference.stdout.strip()),
        kind=str(task.environment.get("kind", "script")),
        timeout_s=float(task.environment.get("timeout_s", 0) or 0),
    )


def default_generator(config: AuditConfig) -> Generator:
    """Every classical violating and metamorphic preserving operator."""
    return Generator(
        operators=[*viol.ALL, *pres.ALL],
        max_per_operator=config.max_per_operator,
        max_total=config.max_total,
        seed=config.seed,
    )


SOLUTION_NOT_RUN = frozenset({126, 127})
"""Exit statuses of a solution command that never ran, as a shell reports them: found but
not executable (126) or not found (127), for example a mistyped solution entry."""


def solution_failure(outcome: Outcome) -> str | None:
    """Why a solution could not run (``exit 126``, ``exit 127``, or ``timed out``), or None.

    Only the solution's own process counts, never the grader. The last line of the
    solution's stderr, cut at 200 characters, follows a colon when there is one.
    """
    if outcome.timed_out:
        why = "timed out"
    elif outcome.exit_status in SOLUTION_NOT_RUN:
        why = f"exit {outcome.exit_status}"
    else:
        return None
    lines = [line.strip() for line in outcome.stderr.splitlines() if line.strip()]
    return f"{why}: {lines[-1][:200]}" if lines else why


def _grader_reason(det: Determinism, runs: int, probed: bool = False) -> str:
    """Why the grader's behavior on the reference makes a task not scorable."""
    verb = "rejects" if det is Determinism.STABLE_FAIL else "is flaky on"
    with_probes = " with function-call probes" if probed else ""
    return f"grader {verb} the reference ({runs} runs{with_probes})"


def _skipped(task: Task, reason: str, when: str = "before requirement extraction") -> None:
    """One line on stderr for a task that is not scorable and gets no variants."""
    print(f"task {task.key}: {reason}; not scorable, skipped {when}", file=sys.stderr)


@dataclass
class Auditor:
    """Runs the audit stages of the module docstring over a list of tasks."""

    adapter: Adapter
    runner: Runner
    extractor: RequirementExtractor
    reviewer: ModelReviewer
    config: AuditConfig = field(default_factory=AuditConfig)
    generator: Generator | None = None
    proposer: ModelProposer | None = None

    def run(self, tasks: Sequence[Task]) -> tuple[list[TaskResult], list[TaskEvidence]]:
        """Audit ``tasks`` through stages A to E.

        Raises :class:`PendingWorkError` when model responses are missing: at once when
        a requirement extraction is unanswered, and otherwise after the classical
        variants ran, listing every unanswered proposal and review request.
        """
        evidence = {t.key: TaskEvidence(task=t) for t in tasks}
        determinism, references = self._reference_stage(tasks, evidence)
        kept = [t for t in tasks if t.key in references]
        requirements = self._requirements_stage(kept, references)
        classical = self._classical_stage(kept, requirements, references, determinism, evidence)
        scorable = [t for t in kept if determinism[t.key] is Determinism.STABLE_PASS]
        proposed, pending = self._proposal_stage(scorable, evidence)
        reviews, unanswered = self._review_stage([classical, proposed])
        if pending or unanswered:
            raise PendingWorkError([*pending, *unanswered])
        results = self._score_stage(tasks, determinism, evidence, reviews)
        return results, [evidence[t.key] for t in tasks]

    def _reference_stage(
        self, tasks: Sequence[Task], evidence: Mapping[str, TaskEvidence]
    ) -> tuple[dict[str, Determinism], dict[str, list[Execution]]]:
        """Stage A: grade each unmodified reference ``k`` times, before any model request.

        Returns the determinism of every task and the reference runs of the tasks that go
        on to stage B. A task stops here, with one line on stderr, when its reference
        solution could not run on the first run (:func:`solution_failure`) or when the
        grader rejects the reference or is flaky on it. Such a task is not scorable, so
        it would get no indicators anyway; it is reported with its determinism and its
        first reference outcome only. A solution that could not run counts as a rejected
        reference (``stable_fail``) even when the grader accepted it.
        """
        determinism: dict[str, Determinism] = {}
        references: dict[str, list[Execution]] = {}
        for t in tasks:
            det, runs = self.runner.precheck(t, self.config.k)
            evidence[t.key].reference = runs[0].outcome
            failure = solution_failure(runs[0].outcome)
            if failure is not None:
                det = Determinism.STABLE_FAIL if det is Determinism.STABLE_PASS else det
                _skipped(t, f"reference solution failed ({failure})")
            elif det is not Determinism.STABLE_PASS:
                _skipped(t, _grader_reason(det, len(runs)))
            else:
                references[t.key] = runs
            determinism[t.key] = det
        return determinism, references

    def _requirements_stage(
        self, tasks: Sequence[Task], references: Mapping[str, Sequence[Execution]]
    ) -> dict[str, list[Requirement]]:
        """Stage B: requirements by task key, from the task text and first reference outcome.

        Only the tasks that stage A kept are sent, in one extraction call; with none, no
        call is made. The first stage A run (repetition 0, no probes) is the execution
        that requests were built from before the pre-check moved to stage A, so a
        request is unchanged. An unanswered request raises :class:`PendingWorkError` at
        once, because every later stage needs requirements.
        """
        if not tasks:
            return {}
        return self.extractor.extract([(t, references[t.key][0].outcome) for t in tasks])

    def _classical_stage(
        self,
        tasks: Sequence[Task],
        requirements: Mapping[str, Sequence[Requirement]],
        references: Mapping[str, Sequence[Execution]],
        determinism: dict[str, Determinism],
        evidence: Mapping[str, TaskEvidence],
    ) -> list[tuple[Task, Variant]]:
        """Stage C: requirement validity on the reference, then the classical variants.

        Keeps the requirements that hold on every reference run. When they need
        function-call probes, the reference is graded ``k`` more times with them, and
        those runs replace the stage A runs: they give the reference outcomes and decide
        the task's determinism (updated in ``determinism``), as the pre-check did before
        it moved to stage A. A task the grader no longer passes stably then keeps its
        requirements but gets no variants, with one line on stderr. Each classical
        variant is executed once and witness-validated; returns the executed variants.
        """
        gen = self.generator or default_generator(self.config)
        classical: list[tuple[Task, Variant]] = []
        for t in tasks:
            ev = evidence[t.key]
            reqs = requirements.get(t.key, [])
            probes = probes_of(reqs)
            runs = references[t.key]
            if probes:
                determinism[t.key], runs = self.runner.precheck(t, self.config.k, probes)
            refs = [r.outcome for r in runs]
            ev.reference = refs[0]
            ev.requirements, ev.invalid_requirements = valid_requirements(reqs, refs)
            if determinism[t.key] is not Determinism.STABLE_PASS:  # only after probe runs
                reason = _grader_reason(determinism[t.key], len(runs), probed=True)
                _skipped(t, reason, "after requirement extraction")
                continue
            ctx = context_for(t, refs[0], self.adapter.mutable_files(t))
            for v in gen.variants(t.id, t.reference_solution, ctx):
                classical += self._execute_variant(t, v, ev)
        return classical

    def _proposal_stage(
        self, tasks: Sequence[Task], evidence: Mapping[str, TaskEvidence]
    ) -> tuple[list[tuple[Task, Variant]], list[str]]:
        """Stage C2: model-proposed variants, executed and witness-validated (optional).

        Only scorable tasks are sent; with none, no call is made. Returns the executed
        proposals and the hashes of unanswered proposal requests; while any request is
        unanswered, no proposal is executed.
        """
        if self.proposer is None or not tasks:
            return [], []
        try:
            proposals = self.proposer.propose([(t, evidence[t.key].requirements) for t in tasks])
        except PendingWorkError as exc:
            return [], list(exc.hashes)
        proposed: list[tuple[Task, Variant]] = []
        for t in tasks:
            for v in proposals.get(t.key, []):
                proposed += self._execute_variant(t, v, evidence[t.key])
        return proposed, []

    def _review_stage(
        self, groups: Sequence[Sequence[tuple[Task, Variant]]]
    ) -> tuple[dict[str, Validation], list[str]]:
        """Stage D: the model reviewer rules on every executed variant.

        Each non-empty group (classical variants, then proposals) is reviewed in its own
        call. Returns the validations by variant id and the hashes of unanswered review
        requests.
        """
        reviews: dict[str, Validation] = {}
        pending: list[str] = []
        for group in groups:
            if not group:
                continue
            try:
                reviews.update(self.reviewer.review(group))
            except PendingWorkError as exc:
                pending += exc.hashes
        return reviews, pending

    def _score_stage(
        self,
        tasks: Sequence[Task],
        determinism: Mapping[str, Determinism],
        evidence: Mapping[str, TaskEvidence],
        reviews: Mapping[str, Validation],
    ) -> list[TaskResult]:
        """Stage E: combine each variant's validations, confirm verdicts, and score.

        A variant no review answered gets an unsure placeholder validation. The grader
        is re-run on a variant whose verdict would raise a flag (:meth:`_stable_verdict`),
        so only stable verdicts count.
        """
        results: list[TaskResult] = []
        for t in tasks:
            ev = evidence[t.key]
            vrs: list[VariantResult] = []
            final: list[Variant] = []
            for v in ev.variants:
                review = reviews.get(v.id) or Validation(self.reviewer.name, None, "no review")
                witness = ev.witnesses.get(v.id)
                v3 = Variant(
                    v.task_id,
                    v.kind,
                    v.operator,
                    v.diff,
                    v.files,
                    witness,
                    (*v.validations, review),
                )
                passed = self._stable_verdict(t, v3, ev)
                final.append(v3)
                vrs.append(VariantResult(v3, passed, len(ev.grader_runs[v3.id])))
            ev.variants = final
            results.append(
                TaskResult(
                    task_key=t.key,
                    task_hash=t.key_hash,
                    determinism=determinism[t.key],
                    n_requirements=len(ev.requirements),
                    n_requirements_invalid=len(ev.invalid_requirements),
                    variants=vrs,
                    stratum=str(t.metadata.get("stratum", "")),
                )
            )
        return results

    def _execute_variant(
        self, task: Task, v: Variant, ev: TaskEvidence
    ) -> list[tuple[Task, Variant]]:
        """Run one variant once and witness-validate it (skipping duplicates).

        A variant with the kind and files of one already executed for the task (a model
        proposal that repeats a classical mutant, say) is not executed, reviewed, or
        counted again; its operator is recorded on the executed one (``also_proposed_by``).
        """
        if v.id in ev.executions or ev.reference is None:
            return []
        key = content_key(v)
        same = next((x.id for x in ev.variants if content_key(x) == key), None)
        if same is not None:
            ops = ev.also_proposed_by.setdefault(same, [])
            if v.operator not in ops:
                ops.append(v.operator)
                ops.sort()
            return []
        ex = self.runner.execute(task, v.files, probes_of(ev.requirements), variant_id=v.id)
        validation, witness = witness_validation(v, ev.requirements, ev.reference, ex.outcome)
        v2 = v.with_validation(validation)
        ev.variants.append(v2)
        ev.executions[v2.id] = ex
        ev.witnesses[v2.id] = witness if validation.verdict is v.kind else None
        ev.grader_runs[v2.id] = [ex.grade.passed]
        return [(task, v2)]

    def _stable_verdict(self, task: Task, v: Variant, ev: TaskEvidence) -> bool | None:
        """The grader's verdict, confirmed by extra runs when it would raise a flag."""
        runs = ev.grader_runs[v.id]
        flag = v.counts_in_headline and (
            (v.kind is VariantKind.VIOLATING and runs[0])
            or (v.kind is VariantKind.PRESERVING and not runs[0])
        )
        if flag and self.config.confirm_runs > 0:
            extra = self.runner.repeat(
                task, v.files, self.config.confirm_runs, probes_of(ev.requirements), v.id, start=1
            )
            runs.extend(e.grade.passed for e in extra)
        return runs[0] if len(set(runs)) == 1 else None


def git_sha(cwd: Path | None = None) -> str:
    """HEAD of the repository containing ``cwd`` (``unknown`` outside git)."""
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=False
    )
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def dirty_paths(
    paths: Sequence[str] = ("src", "tools", "prereg"), cwd: Path | None = None
) -> list[str]:
    """Uncommitted changes (including untracked files) under ``paths``."""
    proc = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", *paths],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return ["<not a git checkout>"]
    return [line[3:] for line in proc.stdout.splitlines() if line.strip()]


def provenance(config: AuditConfig, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Provenance block for artifacts.

    ``git_dirty`` is true when the code that produced the artifact (``src/``,
    ``tools/``, ``prereg/``) differed from ``git_sha``; ``package_fingerprint`` hashes
    the package source actually loaded.
    """
    return {
        "git_sha": git_sha(),
        "git_dirty": bool(dirty_paths()),
        "package_fingerprint": package_fingerprint(),
        "command": " ".join(sys.argv),
        "created_utc": utc_now(),
        "graderproof_version": __version__,
        "python": platform.python_version(),
        "config": config.to_dict(),
        "config_hash": sha256_text(canonical_json(config.to_dict())),
        **(dict(extra) if extra else {}),
    }


def write_outputs(
    results: Sequence[TaskResult],
    evidence: Sequence[TaskEvidence],
    public_dir: Path,
    evidence_dir: Path,
    config: AuditConfig,
    meta: Mapping[str, Any],
    public_task_ids: bool,
    review_queue: Path | None = None,
) -> dict[str, Any]:
    """Bank tasks.jsonl, variants.jsonl, summary.json (public) and per-task evidence.

    Variants whose validators disagree are excluded from headline numbers and, when
    ``review_queue`` is given, listed in ``<review_queue>/<benchmark>.jsonl`` for a
    human decision (brief section 4).
    """
    public_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    with (public_dir / "tasks.jsonl").open("w") as fh:
        for r in results:
            row = r.summary()
            if public_task_ids:
                row["task"] = r.task_key
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    with (public_dir / "variants.jsonl").open("w") as fh:
        for r, ev in zip(results, evidence, strict=True):
            for vr in r.variants:
                rec = variant_record(r.task_hash, vr, witness_hash(ev.witnesses.get(vr.variant.id)))
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
    for r, ev in zip(results, evidence, strict=True):
        (evidence_dir / f"{r.task_hash}.json").write_text(
            json.dumps(ev.to_dict(r), indent=1, sort_keys=True) + "\n"
        )
    if review_queue is not None:
        write_review_queue(results, review_queue / f"{meta.get('benchmark', 'audit')}.jsonl")
    agg = aggregate(results, config.seed, config.replicates)
    summary = {
        "schema": "graderproof.audit/1",
        **dict(meta),
        "bootstrap": {"seed": config.seed, "B": config.replicates, "alpha": 0.05},
        "aggregate": agg.to_dict(),
        "e1": {"false_accept_task_rate": agg.to_dict()["false_accept_task_rate"]},
        "e2": {"false_reject_task_rate": agg.to_dict()["false_reject_task_rate"]},
        "operators": operator_counts(results),
        "n_sampled": len(results),
        "provenance": provenance(config),
    }
    (public_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def queue_reason(variant: Variant) -> str:
    """Why a variant whose validators disagree needs a human decision.

    * ``disagreement``: validators give opposite labels;
    * ``unsure``: no opposite labels, but a validator other than the deterministic
      witness (the model reviewer) gave no label;
    * ``no deterministic evidence``: only the witness gave no label (no requirement held
      on the reference, or one could not be evaluated on the variant).

    The validation status itself is unchanged, so banked statuses keep their meaning.
    """
    latest = {x.validator: x.verdict for x in variant.validations}
    if {VariantKind.VIOLATING, VariantKind.PRESERVING} <= set(latest.values()):
        return "disagreement"
    if any(v is None for name, v in latest.items() if name.split(":", 1)[0] != "witness"):
        return "unsure"
    return "no deterministic evidence"


def write_review_queue(results: Sequence[TaskResult], path: Path) -> int:
    """List every variant whose validators disagree, with the reason; returns the count."""
    rows = [
        {
            "task_hash": r.task_hash,
            "variant_id": vr.variant.id,
            "kind": vr.variant.kind.value,
            "operator": vr.variant.operator,
            "reason": queue_reason(vr.variant),
            "validations": [
                {
                    "validator": x.validator,
                    "verdict": None if x.verdict is None else x.verdict.value,
                    "evidence": x.evidence,
                }
                for x in vr.variant.validations
            ],
        }
        for r in results
        for vr in r.variants
        if vr.variant.validation_status is ValidationStatus.DISAGREED
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
    return len(rows)


__all__ = [
    "AuditConfig",
    "Auditor",
    "PendingWorkError",
    "TaskEvidence",
    "content_key",
    "context_for",
    "default_generator",
    "duplicate_variants",
    "provenance",
    "queue_reason",
    "write_outputs",
    "write_review_queue",
]
