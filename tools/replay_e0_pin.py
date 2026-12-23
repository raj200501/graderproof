#!/usr/bin/env python3
"""Run the frozen E0 audit for tools/replay_e0.sh, pinning its one clock-dependent item.

tools/replay_e0.sh runs this file with the interpreter of a checkout of the E0
provenance commit, so the ``graderproof`` imported here is the frozen code, unedited.
The recorded audit command (``provenance.command`` in ``artifacts/e0/summary.json``) is
replayed with its path options (``--store``, ``--ledger``, ``--out``, ``--evidence``,
``--cache``, ``--review-queue``) moved under the replay directory and with model calls
disabled, so every model answer must come from the banked store.

One requirements item cannot match the banked store by itself: the reference solution
of ``tasks:sales-report`` writes the current UTC time into ``report.json``
(``generated_at``), and the extraction request embeds the reference outcome. Before the
request is hashed, the item's copy of that file is replaced by the text banked in the
store's requirements request, and only when the two texts differ in nothing but the
``generated_at`` value. Nothing else is changed. A pin that is refused or never applied
is reported, and the audit then stops on the unanswered item.

Usage (from the frozen checkout, with its interpreter)::

    .venv/bin/python -I <repo>/tools/replay_e0_pin.py --summary <repo>/artifacts/e0/summary.json \\
        --replay-dir <repo>/runs/replay-e0 --store <store copy> --ledger <ledger copy>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# task key -> file in the reference outcome -> the JSON field that holds the clock time
PINS: dict[str, dict[str, str]] = {"tasks:sales-report": {"report.json": "generated_at"}}
PURPOSE = "requirements"


def replay_argv(command: str, replay_dir: Path, store: Path, ledger: Path) -> list[str]:
    """The recorded ``graderproof audit`` arguments with every output path moved.

    ``--store`` and ``--ledger`` point at the given copies; ``--out``, ``--evidence``,
    ``--cache``, and ``--review-queue`` go under ``replay_dir`` (added when the recorded
    command omits them, so nothing is written into the frozen checkout). All other
    arguments are kept as recorded.
    """
    words = shlex.split(command)
    if len(words) < 2 or words[1] != "audit":
        raise ValueError(f"not a recorded 'graderproof audit' command: {command[:80]!r}")
    out = replay_dir / "out"
    paths = {
        "--store": store,
        "--ledger": ledger,
        "--out": out,
        "--evidence": out / "evidence",
        "--cache": replay_dir / "cache",
        "--review-queue": replay_dir / "review_queue",
    }
    args = words[1:]
    result: list[str] = []
    seen: set[str] = set()
    i = 0
    while i < len(args):
        word = args[i]
        name, eq, _ = word.partition("=")
        if name in paths:
            seen.add(name)
            result += [name, str(paths[name])]
            i += 1 if eq else 2
            continue
        result.append(word)
        i += 1
    for name, path in paths.items():
        if name not in seen:
            result += [name, str(path)]
    return result


def field_value(text: str, name: str) -> str | None:
    """The string value of the first ``"name": "..."`` pair in JSON text, if any."""
    m = re.search(rf'"{re.escape(name)}"\s*:\s*"([^"\\]*)"', text)
    return m.group(1) if m else None


def pin_text(replayed: str, banked: str, name: str) -> str | None:
    """``banked`` when ``replayed`` equals it except for the value of field ``name``.

    The comparison is on the exact text: the replayed value of the field is swapped for
    the banked one, and the result must equal ``banked`` byte for byte. Returns None
    when the field is missing from either text or anything else differs.
    """
    old, new = field_value(replayed, name), field_value(banked, name)
    if old is None or new is None:
        return None
    pattern = rf'("{re.escape(name)}"\s*:\s*)"{re.escape(old)}"'
    swapped, n = re.subn(pattern, lambda m: f'{m.group(1)}"{new}"', replayed, count=1)
    return banked if n == 1 and swapped == banked else None


def banked_files(store: Path, item_id: str, purpose: str = PURPOSE) -> dict[str, str] | None:
    """``reference_outcome.files`` of the banked ``purpose`` item ``item_id``.

    Read from the request files under ``<store>/requests/``. Returns None when no banked
    request holds the item, or when two hold it with different reference files.
    """
    found: list[dict[str, str]] = []
    for path in sorted((store / "requests").glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, Mapping) or doc.get("purpose") != purpose:
            continue
        for item in doc.get("items") or []:
            if isinstance(item, Mapping) and item.get("id") == item_id:
                files = (item.get("reference_outcome") or {}).get("files") or {}
                found.append({str(k): str(v) for k, v in dict(files).items()})
    if not found or any(f != found[0] for f in found):
        return None
    return found[0]


@dataclass
class Pinner:
    """Pins the clock field of the reference files named in ``pins`` to banked values."""

    store: Path
    pins: Mapping[str, Mapping[str, str]] = field(default_factory=lambda: PINS)
    applied: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)

    def pin_item(self, task_key: str, item: dict[str, Any]) -> dict[str, Any]:
        """``item`` with the pinned reference files replaced by their banked text."""
        wanted = self.pins.get(task_key)
        if not wanted:
            return item
        self.seen.add(task_key)
        files = item.get("reference_outcome", {}).get("files", {})
        banked = banked_files(self.store, str(item.get("id")))
        for rel, name in wanted.items():
            where = f"{task_key} {rel} {name}"
            if banked is None or rel not in banked or rel not in files:
                self.refused.append(f"{where}: no single banked {PURPOSE} item to pin to")
                continue
            pinned = pin_text(str(files[rel]), banked[rel], name)
            if pinned is None:
                self.refused.append(f"{where}: the texts differ beyond the {name} value")
                continue
            was, now = field_value(str(files[rel]), name), field_value(pinned, name)
            files[rel] = pinned
            self.applied.append(f"{where}: replayed {was} served as the banked {now}")
        return item

    def report(self) -> list[str]:
        """One line per pin applied, refused, or never reached."""
        lines = [f"pinned {a}" for a in self.applied]
        lines += [f"NOT pinned {r}" for r in self.refused]
        lines += [f"NOT pinned {k}: task never reached" for k in self.pins if k not in self.seen]
        return lines


def install(pinner: Pinner, extractor: Any) -> None:
    """Wrap ``extractor.item`` (the frozen ``RequirementExtractor`` class) with ``pinner``."""
    original = extractor.item

    def item(self: Any, task: Any, reference: Any) -> dict[str, Any]:
        out: dict[str, Any] = original(self, task, reference)
        return pinner.pin_item(str(task.key), out)

    extractor.item = item


def main(argv: Sequence[str] | None = None) -> int:
    """Replay the recorded audit; returns its exit status."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--summary", type=Path, required=True, help="banked artifacts/e0/summary.json")
    ap.add_argument("--replay-dir", type=Path, required=True, help="where outputs are written")
    ap.add_argument("--store", type=Path, required=True, help="copy of the banked E0 store")
    ap.add_argument("--ledger", type=Path, required=True, help="copy of the banked ledger")
    args = ap.parse_args(argv)
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    command = str(summary["provenance"]["command"])
    audit_argv = replay_argv(command, args.replay_dir, args.store, args.ledger)
    print(f"replay-e0: graderproof {shlex.join(audit_argv)}", file=sys.stderr, flush=True)
    os.environ["GRADERPROOF_NO_MODEL_CALLS"] = "1"

    from graderproof import cli, validate
    from graderproof.models import ModelCallBlockedError

    pinner = Pinner(args.store)
    install(pinner, validate.RequirementExtractor)
    try:
        code = cli.main(audit_argv)
    except ModelCallBlockedError as exc:
        print(f"replay-e0: the banked store does not answer an item: {exc}", file=sys.stderr)
        code = 1
    for line in pinner.report():
        print(f"replay-e0: {line}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
