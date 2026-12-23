#!/usr/bin/env python3
"""Recompute the headline numbers from banked rows and compare them with the artifacts.

``make verify`` runs this offline and with model calls disabled; it takes seconds. Each
check prints one line, ``verify: <check> OK|FAIL <evidence>``, and the last line is
``verify: PASS (<n> checks)`` or ``verify: FAIL (<k> of <n> checks failed)``, with exit
status 0 or 1. The checks:

* ``e0-results``: ``graderproof e0-score`` recomputes the E0 results (recall, precision,
  their intervals, and the per-task rows) from artifacts/e0/tasks.jsonl, the committed
  labels, and artifacts/e0/adjudication.json, with the banked seed and replicate count,
  into ``<out>/e0-results.json``. It must equal artifacts/e0/results.json apart from
  ``provenance``, which records the commit, machine, and time of the run.
* ``e0-tables``: tools/e0_tables.py rebuilds the E0 report tables from those recomputed
  results into ``<out>/e0-tables.json``; it must equal artifacts/e0/tables.json.
* ``e1-tables``: ``tools/e1_tables.py --check`` (the preregistered E1/E2 summaries).
* ``e0-duplicates``: ``tools/e0_duplicates.py --check`` (the E0 solutions counted twice
  before D54, and what dropping the repeats changes).
* ``aggregate <dir>``: for artifacts/e0 and every artifacts/audit/<benchmark>, the summary's
  ``aggregate`` (and its ``e1`` and ``e2`` copies) must equal a recomputation from the
  banked rows. Flags and per-task mutation scores are recomputed from variants.jsonl and
  must match tasks.jsonl (the rules of gate G7, ``ship_check.audit_table``); then the task
  and variant counts, the false accept and false reject task rates with their percentile
  bootstrap intervals (the summary's seed, and seed + 1 for false rejects, with its B), the
  mean mutation score, and the validator agreement follow from those rows.
* ``freshness``: ``tools/freshness.py``, every live number in the documents still
  re-derives from its artifact.

Floats compare within 1e-12. Outputs go under ``runs/verify/`` (``--out``); nothing
tracked is written.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ship_check as sc

REPO = Path(__file__).resolve().parent.parent
FLOAT_TOL = 1e-12
E0_RESULTS = "artifacts/e0/results.json"
E0_TABLES = "artifacts/e0/tables.json"


@dataclass(frozen=True)
class Check:
    """Outcome of one check."""

    name: str
    ok: bool
    evidence: str


def same(a: Any, b: Any) -> bool:
    """JSON equality, except that numbers compare within :data:`FLOAT_TOL`.

    Booleans equal only booleans, so ``True`` never equals ``1``.
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return abs(a - b) <= FLOAT_TOL
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and bool(a == b)


def differing_keys(
    a: Mapping[str, Any], b: Mapping[str, Any], ignore: Iterable[str] = ()
) -> list[str]:
    """Top-level keys whose values differ between ``a`` and ``b``, minus ``ignore``."""
    keys = (set(a) | set(b)) - set(ignore)
    return sorted(k for k in keys if k not in a or k not in b or not same(a[k], b[k]))


def run(cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a command offline (model calls disabled) and capture its output."""
    env = {**os.environ, "GRADERPROOF_NO_MODEL_CALLS": "1"}
    return subprocess.run(list(cmd), cwd=cwd, env=env, capture_output=True, text=True, check=False)


def last_line(text: str) -> str:
    """The last non-empty line of ``text`` that is not a uv warning."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("warning:")]
    return lines[-1] if lines else "(no output)"


def load(path: Path) -> Any:
    """Parse a JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def check_e0_results(repo: Path, out: Path) -> Check:
    """``graderproof e0-score`` into ``out`` equals the banked results, provenance aside."""
    name = "e0-results"
    banked = load(repo / E0_RESULTS)
    boot = banked.get("bootstrap", {})
    target = out / "e0-results.json"
    target.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", "graderproof.cli", "e0-score", "--seed", str(boot.get("seed"))]
    cmd += ["--replicates", str(boot.get("B")), "--out", str(target)]
    proc = run(cmd, repo)
    if proc.returncode != 0 or not target.is_file():
        return Check(name, False, f"graderproof e0-score failed: {last_line(proc.stderr)}")
    diff = differing_keys(load(target), banked, ignore=("provenance",))
    if diff:
        return Check(name, False, f"{target} differs from {E0_RESULTS} in {diff}")
    return Check(
        name,
        True,
        f"graderproof e0-score (seed {boot.get('seed')}, B {boot.get('B')}) reproduces "
        f"{E0_RESULTS} from the banked rows, labels, and adjudication (provenance ignored)",
    )


def check_e0_tables(repo: Path, out: Path) -> Check:
    """tools/e0_tables.py on the recomputed results equals the banked tables."""
    name = "e0-tables"
    results = out / "e0-results.json"
    if not results.is_file():
        return Check(name, False, "needs the recomputed results of the e0-results check")
    target = out / "e0-tables.json"
    cmd = [sys.executable, str(repo / "tools" / "e0_tables.py"), "--results", str(results)]
    proc = run([*cmd, "--out", str(target)], repo)
    if proc.returncode != 0:
        return Check(name, False, f"tools/e0_tables.py failed: {last_line(proc.stderr)}")
    diff = differing_keys(load(target), load(repo / E0_TABLES))
    if diff:
        return Check(name, False, f"{target} differs from {E0_TABLES} in {diff}")
    return Check(name, True, f"tools/e0_tables.py on the recomputed results reproduces {E0_TABLES}")


def check_e1_tables(repo: Path) -> Check:
    """``tools/e1_tables.py --check``."""
    proc = run([sys.executable, str(repo / "tools" / "e1_tables.py"), "--check"], repo)
    text = last_line(proc.stdout + proc.stderr)
    return Check("e1-tables", proc.returncode == 0, f"tools/e1_tables.py --check: {text}")


def check_e0_duplicates(repo: Path) -> Check:
    """``tools/e0_duplicates.py --check``."""
    proc = run([sys.executable, str(repo / "tools" / "e0_duplicates.py"), "--check"], repo)
    text = last_line(proc.stdout + proc.stderr)
    return Check("e0-duplicates", proc.returncode == 0, f"tools/e0_duplicates.py --check: {text}")


def estimate(values: Sequence[bool], seed: int, replicates: int) -> dict[str, Any] | None:
    """``{point, ci, n}`` of the share of true values, as ship-check recomputes it."""
    point = sc.ratio(sum(values), len(values))
    ci = sc.bootstrap_ci(len(values), sc.mean_of(values), seed, replicates)
    if point is None or ci is None:
        return None
    return {"point": point, "ci": [ci[0], ci[1]], "n": len(values)}


def recompute_aggregate(adir: Path, where: str, seed: int, replicates: int) -> dict[str, Any]:
    """The summary ``aggregate`` recomputed from tasks.jsonl and variants.jsonl.

    Raises :class:`ship_check.GateError` when a task row's flag or mutation score differs
    from its recomputation from the variants.
    """
    rows = sc.audit_table(adir, where)
    variants = sc.read_rows(adir / "variants.jsonl", f"{where}/variants.jsonl")
    by_task: dict[str, list[dict[str, Any]]] = {}
    for v in variants:
        by_task.setdefault(str(v.get("task_hash")), []).append(v)
    scorable = [r for r in rows if r.scorable]
    scores: list[float] = []
    for r in rows:
        killed = [
            v["grader_passed"] is False
            for v in by_task.get(r.task_hash, [])
            if sc.is_counted(v) and v.get("kind") == "violating"
        ]
        score = sum(killed) / len(killed) if r.scorable and killed else None
        if "mutation_score" in r.row:
            sc.need(
                same(r.row["mutation_score"], score),
                f"{where}: task {r.task_hash[:12]} mutation_score is {r.row['mutation_score']!r}; "
                f"recomputed from variants.jsonl it is {score}",
            )
        if score is not None:
            scores.append(score)
    judged = agree = unsure = 0
    for v in variants:
        vals = [x for x in v.get("validations") or [] if isinstance(x, Mapping)]
        verdicts = [x.get("verdict") for x in vals]
        unsure += any(x is None for x in verdicts)
        if len({x.get("validator") for x in vals}) >= 2 and all(x is not None for x in verdicts):
            judged += 1
            agree += len(set(verdicts)) == 1
    headline = sum(1 for v in variants if v.get("counted_in_headline") is True)
    return {
        "n_tasks": len(rows),
        "n_scorable": len(scorable),
        "n_flaky": sum(1 for r in rows if r.determinism == "flaky"),
        "n_reference_rejected": sum(1 for r in rows if r.determinism == "stable_fail"),
        "false_accept_task_rate": estimate([r.false_accept for r in scorable], seed, replicates),
        "false_reject_task_rate": estimate(
            [r.false_reject for r in scorable], seed + 1, replicates
        ),
        "mean_mutation_score": sum(scores) / len(scores) if scores else None,
        "agreement_rate": agree / judged if judged else None,
        "n_headline_variants": headline,
        "n_excluded_variants": len(variants) - headline,
        "n_unsure_variants": unsure,
    }


def check_aggregate(repo: Path, adir: Path) -> Check:
    """A summary's aggregate (and e1, e2 copies) equals its recomputation from the rows."""
    where = adir.relative_to(repo).as_posix()
    name = f"aggregate {where}"
    try:
        summary = sc.load_obj(adir / "summary.json", f"{where}/summary.json")
        seed, replicates, _ = sc.bootstrap_params(summary, f"{where}/summary.json")
        got = recompute_aggregate(adir, where, seed, replicates)
    except sc.GateError as exc:
        return Check(name, False, str(exc))
    stated = summary.get("aggregate")
    if not isinstance(stated, Mapping):
        return Check(name, False, f"{where}/summary.json has no aggregate")
    diff = [f"aggregate.{k}" for k in differing_keys(stated, got)]
    for part, key in (("e1", "false_accept_task_rate"), ("e2", "false_reject_task_rate")):
        block = summary.get(part)
        if isinstance(block, Mapping) and not same(block.get(key), got[key]):
            diff.append(f"{part}.{key}")
    if diff:
        return Check(name, False, f"{where}/summary.json differs from its recomputation in {diff}")
    n_variants = got["n_headline_variants"] + got["n_excluded_variants"]
    return Check(
        name,
        True,
        f"summary.json aggregate matches its recomputation from {got['n_tasks']} task rows "
        f"and {n_variants} variant rows (seed {seed}, B {replicates})",
    )


def audit_dirs(repo: Path) -> list[Path]:
    """artifacts/e0 and every artifacts/audit/<benchmark> with a summary and task rows."""
    dirs = [repo / "artifacts" / "e0", *sorted((repo / "artifacts" / "audit").glob("*"))]
    return [d for d in dirs if (d / "summary.json").is_file() and (d / "tasks.jsonl").is_file()]


def check_freshness(repo: Path) -> Check:
    """``tools/freshness.py``: the documents' live numbers re-derive from the artifacts."""
    proc = run([sys.executable, str(repo / "tools" / "freshness.py")], repo)
    docs = [ln for ln in proc.stdout.splitlines() if ln.startswith("freshness: ") and " OK " in ln]
    if proc.returncode != 0:
        return Check("freshness", False, f"tools/freshness.py: {last_line(proc.stdout)}")
    return Check(
        "freshness",
        True,
        f"every live number in {len(docs)} documents re-derives from its artifact",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run every check; returns 0 when all pass."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=REPO / "runs" / "verify", help="output dir")
    args = ap.parse_args(argv)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    checks = [check_e0_results(REPO, out), check_e0_tables(REPO, out), check_e1_tables(REPO)]
    checks.append(check_e0_duplicates(REPO))
    checks += [check_aggregate(REPO, d) for d in audit_dirs(REPO)]
    checks.append(check_freshness(REPO))
    for c in checks:
        print(f"verify: {c.name} {'OK' if c.ok else 'FAIL'} {c.evidence}")
    failed = sum(1 for c in checks if not c.ok)
    if failed:
        print(f"verify: FAIL ({failed} of {len(checks)} checks failed)")
        return 1
    print(f"verify: PASS ({len(checks)} checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
