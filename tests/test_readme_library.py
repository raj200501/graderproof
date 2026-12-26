"""The README's "Use it as a library" snippet runs as written (audit finding CQ-16).

It is the offline demo's wiring through the package-root API. Run from the repository
root with model calls disabled, it must print each demo task's mutation score and flags
as the demo's golden output states them, and leave the usage ledger untouched.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "artifacts" / "usage" / "ledger.jsonl"


def snippet() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("**Use it as a library.**")
    m = re.compile(r"```python\n(.*?)```", re.S).search(readme, start)
    assert m is not None, "the library section has a python block"
    return m.group(1)


def golden_rows() -> dict[str, tuple[str, bool, bool]]:
    """Task key: (mutation score to two places, false accept, false reject)."""
    name = "demo_output.macos.txt" if sys.platform == "darwin" else "demo_output.txt"  # D66
    text = (ROOT / "tests" / "golden" / name).read_text(encoding="utf-8")
    rows = {}
    for block in text.split("\n\n"):
        lines = block.splitlines()
        if not lines or not lines[0].startswith("task demo:"):
            continue
        key = lines[0].split(": ")[0].removeprefix("task ")
        m = re.search(r"mutation score (\S+); equivalent variants \d+; flags: (.*)", block)
        assert m is not None, block
        rows[key] = (m.group(1), "FALSE ACCEPT" in m.group(2), "FALSE REJECT" in m.group(2))
    return rows


def test_the_template_and_the_readme_carry_the_same_snippet() -> None:
    template = (ROOT / "docs" / "templates" / "README.md.in").read_text(encoding="utf-8")
    assert snippet() in template


def test_the_library_snippet_reproduces_the_demo() -> None:
    before = hashlib.sha256(LEDGER.read_bytes()).hexdigest()
    env = {**os.environ, "GRADERPROOF_NO_MODEL_CALLS": "1"}
    proc = subprocess.run(
        [sys.executable, "-c", snippet()],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    printed = {}
    for line in proc.stdout.splitlines():
        key, score, fa, fr = line.split()
        shown = "n/a" if score == "None" else f"{float(score):.2f}"  # None: not scored
        printed[key] = (shown, fa == "True", fr == "True")
    assert printed == golden_rows()
    assert hashlib.sha256(LEDGER.read_bytes()).hexdigest() == before
