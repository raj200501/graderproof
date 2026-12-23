"""The offline demo's report reads without context (audit finding NC-10).

The renderer changes only the printed text: witnesses, their hashes, and every count
come from the audit unchanged. The golden file is the renderer's output on the demo
(tests/test_audit.py checks that byte for byte), so its shape is checked here too.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from graderproof import demo

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = (ROOT / "tests" / "golden" / "demo_output.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "width", "expected"),
    [
        ("Look up the order.", 72, "Look up the order."),
        ("  spread\n over   lines ", 72, "spread over lines"),
        ("alpha beta gamma delta epsilon", 20, "alpha beta gamma..."),
        ("a" * 30, 20, "a" * 17 + "..."),  # no space in the second half: cut hard
        ("one, two, three, four, five, six", 20, "one, two, three..."),
    ],
)
def test_clip_line(text: str, width: int, expected: str) -> None:
    out = demo.clip_line(text, width)
    assert out == expected
    assert len(out) <= width


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        (
            "order confirm_with_user < refund: 2, 1",
            "refund is call 2 and confirm_with_user is call 3",
        ),
        ("order refund < send_receipt: 3, 2", "send_receipt is call 3 and refund is call 4"),
        ("order a < b: None, 1", "a is never called"),
        ("order a < b: 0, None", "b is never called"),
        ("order a < b: None, None", "neither a nor b is called"),
        ("trajectory lacks get_order", "trajectory lacks get_order"),
        ("order of operations differs", "order of operations differs"),
    ],
)
def test_readable_detail_turns_zero_based_indices_into_call_numbers(
    detail: str, expected: str
) -> None:
    assert demo.readable_detail(detail) == expected


def test_changed_line_prefers_the_first_addition_and_skips_file_headers() -> None:
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n-    return str(n)\n+    return None\n"
    assert demo.changed_line(diff) == "+ return None"
    assert demo.changed_line('--- a/t\n+++ b/t\n@@ -1 +0,0 @@\n-  {"tool": "x"},\n') == (
        '- {"tool": "x"},'
    )
    assert demo.changed_line("") is None


def blocks(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for block in text.split("\n\n"):
        lines = block.splitlines()
        if lines and lines[0].startswith("task demo:"):
            out[lines[0].split(":")[1]] = lines
    return out


def test_flagged_lists_are_cut_at_three_and_say_how_many_more() -> None:
    """Each kind lists at most SHOWN_PER_KIND flagged variants, then '... and N more'."""
    seen_cut = False
    for task, lines in blocks(GOLDEN).items():
        for i, line in enumerate(lines):
            m = re.fullmatch(
                r"  (violating|preserving): .*, (\d+) (accepted|rejected) by grader", line
            )
            if m is None:
                continue
            flagged = int(m.group(2))
            entries, more = 0, None
            for follow in lines[i + 1 :]:
                if not follow.startswith("    "):
                    break
                tail = re.fullmatch(r"    \.\.\. and (\d+) more", follow)
                if tail:
                    more = int(tail.group(1))
                elif not follow.startswith("      "):
                    entries += 1
            assert entries == min(flagged, demo.SHOWN_PER_KIND), (task, line)
            assert more == (
                flagged - demo.SHOWN_PER_KIND if flagged > demo.SHOWN_PER_KIND else None
            )
            seen_cut = seen_cut or more is not None
    assert seen_cut, "the demo has a task whose list is cut"


def test_broken_requirements_are_named_with_their_text_and_witness() -> None:
    refund = blocks(GOLDEN)["refund"]
    i = next(i for i, x in enumerate(refund) if " breaks R3: Before issuing any refund" in x)
    assert refund[i + 1] == "      witness: refund is call 2 and confirm_with_user is call 3"
    assert refund[i + 2].startswith('      change: + {"tool": "refund"')
    assert any("breaks R1 (also R6): Look up the order with get_order." in x for x in refund)


def test_the_two_model_preserving_lines_are_told_apart_by_their_change() -> None:
    status = blocks(GOLDEN)["status-json"]
    changes = [x for x in status if x.startswith("      change: ")]
    assert len(changes) == len(set(changes)) >= 2


def test_the_report_ends_with_its_legend() -> None:
    assert GOLDEN.splitlines()[-len(demo.LEGEND) :] == list(demo.LEGEND)
    assert all(len(line) <= 100 for line in demo.LEGEND)
