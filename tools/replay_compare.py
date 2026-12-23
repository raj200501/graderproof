#!/usr/bin/env python3
"""Compare a replayed audit with the banked one (tools/replay_e0.sh, NC-07).

Reads ``tasks.jsonl``, ``variants.jsonl``, and ``summary.json`` from the replay's output
directory and from the banked directory (``artifacts/e0``) and prints one line each:

* ``tasks.jsonl``: identical rows (and whether byte for byte), or which tasks differ;
* ``variants.jsonl``: the same variant ids, and for each shared id whether the row is
  identical, differs only in ``witness_sha256``, or differs in another field. Witness
  texts can embed dict reprs whose key order differs between runs, so a difference in
  ``witness_sha256`` alone is reported but does not fail the comparison unless
  ``--strict`` is given;
* the summary ``aggregate`` (the headline rates, intervals, and counts): identical or not;
* every other summary field except ``provenance``, ``paths``, and ``model_store``, which
  name the machine, the commit, and file locations.

The last line is ``replay-compare: MATCH``, ``replay-compare: MATCH (witness hashes differ
in N rows)``, or ``replay-compare: DIFFER``; the exit status is 0 for a match and 1
otherwise. ``--json PATH`` also writes these results as a JSON object. ``--bank PATH`` writes
them as a banked artifact instead: directories relative to the repository, plus a
``provenance`` block with the replayed commit (the banked summary's ``git_sha``), the commit
and dirtiness of the checkout that ran the comparison, and the UTC time. Standard library
only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA = "graderproof.replay_compare/1"
IGNORED_SUMMARY_KEYS = ("provenance", "paths", "model_store")
WITNESS = "witness_sha256"
EXAMPLES = 5


def read_rows(path: Path) -> list[dict[str, Any]]:
    """JSON-lines rows (a missing file has none)."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def compare_tasks(replay: Path, banked: Path) -> dict[str, Any]:
    """tasks.jsonl rows of the two directories, compared in order."""
    a, b = read_rows(replay / "tasks.jsonl"), read_rows(banked / "tasks.jsonl")
    differing = [
        str(y.get("task") or y.get("task_hash", "?")) for x, y in zip(a, b, strict=False) if x != y
    ]
    same_bytes = (replay / "tasks.jsonl").is_file() and (banked / "tasks.jsonl").is_file()
    same_bytes = same_bytes and (
        (replay / "tasks.jsonl").read_bytes() == (banked / "tasks.jsonl").read_bytes()
    )
    return {
        "rows_replay": len(a),
        "rows_banked": len(b),
        "identical_rows": len(a) == len(b) and not differing and bool(b),
        "identical_bytes": same_bytes,
        "differing_tasks": differing[:EXAMPLES],
        "n_differing": len(differing) + abs(len(a) - len(b)),
    }


def compare_variants(replay: Path, banked: Path) -> dict[str, Any]:
    """variants.jsonl rows of the two directories, matched by ``variant_id``."""
    a = {str(r.get("variant_id")): r for r in read_rows(replay / "variants.jsonl")}
    b = {str(r.get("variant_id")): r for r in read_rows(banked / "variants.jsonl")}
    shared = [v for v in b if v in a]
    fields: Counter[str] = Counter()
    witness_only: list[str] = []
    other: list[str] = []
    for vid in shared:
        x, y = a[vid], b[vid]
        diff = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
        fields.update(diff)
        if diff == [WITNESS]:
            witness_only.append(vid)
        elif diff:
            other.append(vid)
    same_order = list(a) == list(b)
    return {
        "ids_replay": len(a),
        "ids_banked": len(b),
        "missing_from_replay": sorted(set(b) - set(a))[:EXAMPLES],
        "n_missing_from_replay": len(set(b) - set(a)),
        "extra_in_replay": sorted(set(a) - set(b))[:EXAMPLES],
        "n_extra_in_replay": len(set(a) - set(b)),
        "identical": len(shared) - len(witness_only) - len(other),
        "witness_only": len(witness_only),
        "witness_only_ids": witness_only[:EXAMPLES],
        "other_differences": len(other),
        "other_difference_ids": other[:EXAMPLES],
        "fields_differing": dict(sorted(fields.items())),
        "same_order": same_order,
    }


def compare_summary(replay: Path, banked: Path) -> dict[str, Any]:
    """The ``aggregate`` and the other comparable fields of the two summary.json files."""
    a = json.loads((replay / "summary.json").read_text(encoding="utf-8"))
    b = json.loads((banked / "summary.json").read_text(encoding="utf-8"))
    agg_a, agg_b = a.get("aggregate"), b.get("aggregate")
    agg_keys = sorted(set(agg_a or {}) | set(agg_b or {}))
    rest = sorted((set(a) | set(b)) - {"aggregate", *IGNORED_SUMMARY_KEYS})
    return {
        "aggregate_identical": agg_a == agg_b and agg_b is not None,
        "aggregate_differing": [
            k for k in agg_keys if (agg_a or {}).get(k) != (agg_b or {}).get(k)
        ],
        "other_fields_differing": [k for k in rest if a.get(k) != b.get(k)],
        "ignored_fields": list(IGNORED_SUMMARY_KEYS),
        "aggregate_banked": agg_b,
    }


def verdict(result: Mapping[str, Any], strict: bool) -> str:
    """``match``, ``match-except-witness-hashes``, or ``differ``."""
    t, v, s = result["tasks"], result["variants"], result["summary"]
    same = (
        t["identical_rows"]
        and v["ids_banked"] > 0
        and v["n_missing_from_replay"] == 0
        and v["n_extra_in_replay"] == 0
        and v["other_differences"] == 0
        and s["aggregate_identical"]
        and not s["other_fields_differing"]
    )
    if not same:
        return "differ"
    if v["witness_only"]:
        return "differ" if strict else "match-except-witness-hashes"
    return "match"


def compare(replay: Path, banked: Path, strict: bool = False) -> dict[str, Any]:
    """Every comparison and the verdict, as one JSON-ready object."""
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "replay_dir": str(replay),
        "banked_dir": str(banked),
        "strict": strict,
        "tasks": compare_tasks(replay, banked),
        "variants": compare_variants(replay, banked),
        "summary": compare_summary(replay, banked),
    }
    result["verdict"] = verdict(result, strict)
    return result


def relative(path: Path, root: Path) -> str:
    """``path`` relative to ``root`` as a POSIX path, or unchanged when it lies outside."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def git_state(root: Path) -> tuple[str | None, bool | None]:
    """The checkout's commit and whether it has uncommitted changes (None outside git)."""
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None, None
    return sha, bool(dirty)


def banked_record(
    result: Mapping[str, Any], replay: Path, banked: Path, root: Path, now: str
) -> dict[str, Any]:
    """The comparison as a banked artifact: repository-relative paths and provenance."""
    record = dict(result)
    record["replay_dir"] = relative(replay, root)
    record["banked_dir"] = relative(banked, root)
    summary = json.loads((banked / "summary.json").read_text(encoding="utf-8"))
    prov = summary.get("provenance") if isinstance(summary, dict) else None
    sha, dirty = git_state(root)
    record["provenance"] = {
        "replayed_commit": prov.get("git_sha") if isinstance(prov, dict) else None,
        "compared_at_commit": sha,
        "git_dirty": dirty,
        "created_utc": now,
    }
    return record


def lines(result: Mapping[str, Any]) -> list[str]:
    """The human-readable comparison, one line per part, then the verdict."""
    t, v, s = result["tasks"], result["variants"], result["summary"]
    out: list[str] = []
    if t["identical_rows"]:
        how = "byte for byte" if t["identical_bytes"] else "as parsed rows"
        out.append(f"tasks.jsonl identical ({t['rows_banked']} rows, {how})")
    else:
        out.append(
            f"tasks.jsonl DIFFERS: {t['rows_replay']} replayed rows, {t['rows_banked']} banked, "
            f"{t['n_differing']} differing (first: {t['differing_tasks']})"
        )
    ids = (
        f"the same {v['ids_banked']} variant ids"
        if v["n_missing_from_replay"] == 0 and v["n_extra_in_replay"] == 0
        else f"DIFFERENT ids ({v['n_missing_from_replay']} missing from the replay, "
        f"{v['n_extra_in_replay']} extra)"
    )
    out.append(
        f"variants.jsonl {ids}; {v['identical']} rows identical, {v['witness_only']} differ "
        f"only in {WITNESS}, {v['other_differences']} differ in other fields"
        + (f" {sorted(set(v['fields_differing']) - {WITNESS})}" if v["other_differences"] else "")
    )
    if v["witness_only"]:
        out.append(
            f"  {WITNESS} only (witness text can embed dict reprs whose key order differs "
            f"between runs): first {v['witness_only_ids']}"
        )
    if s["aggregate_identical"]:
        out.append("summary aggregate identical (rates, intervals, and counts)")
    else:
        out.append(f"summary aggregate DIFFERS in {s['aggregate_differing']}")
    if s["other_fields_differing"]:
        out.append(f"other summary fields DIFFER: {s['other_fields_differing']}")
    else:
        out.append(f"other summary fields identical ({', '.join(s['ignored_fields'])} ignored)")
    label = {
        "match": "MATCH",
        "match-except-witness-hashes": f"MATCH (witness hashes differ in {v['witness_only']} rows)",
        "differ": "DIFFER",
    }[str(result["verdict"])]
    out.append(label)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    """Command line; returns 0 for a match and 1 otherwise."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--replay", type=Path, required=True, help="the replay's output directory")
    ap.add_argument("--banked", type=Path, default=Path("artifacts/e0"), help="banked directory")
    ap.add_argument("--json", type=Path, help="also write the comparison here as JSON")
    ap.add_argument("--bank", type=Path, help="write the comparison here as a banked artifact")
    ap.add_argument("--strict", action="store_true", help="fail on witness hash differences too")
    args = ap.parse_args(argv)
    for d in (args.replay, args.banked):
        if not (d / "summary.json").is_file():
            print(f"replay-compare: {d}/summary.json is missing", file=sys.stderr)
            return 1
    result = compare(args.replay, args.banked, args.strict)
    for line in lines(result):
        print(f"replay-compare: {line}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.bank:
        root = Path(__file__).resolve().parent.parent
        now = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = banked_record(result, args.replay, args.banked, root, now)
        args.bank.parent.mkdir(parents=True, exist_ok=True)
        args.bank.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result["verdict"] != "differ" else 1


if __name__ == "__main__":
    raise SystemExit(main())
