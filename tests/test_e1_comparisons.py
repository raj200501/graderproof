"""README.md's comparison of the HumanEval false-accept interval with the preregistered null.

prereg/0002 hypothesizes that each benchmark's task-level false-accept rate exceeds 0.10 (H1).
README.md says that the whole HumanEval interval lies above that value. claimcheck passes the
0.10 inside "rate exceeds 0.10" whatever the sentence says of it (docs/claims/allowlist.tsv),
so these tests check the comparison itself: the sentence is shown with the interval's claims,
and the unrounded lower ends of the bootstrap and the exact interval are above 0.10 (D67).
"""

from __future__ import annotations

import re
from pathlib import Path

import claimcheck
import report

REPO = Path(__file__).resolve().parent.parent
H1_NULL = 0.10  # prereg/0002 H1, written "rate exceeds 0.10" (docs/claims/allowlist.tsv)
# As rendered, with each claim written {KEY} in place of its value.
SENTENCE = (
    "(95% CI {e1.he.fa_lo} to {e1.he.fa_hi}). The preregistered hypothesis is that this rate "
    "exceeds 0.10, and the whole interval lies above that value"
)
LOWER_ENDS = ("e1.he.fa_lo", "e1.he.fa_cp_lo")
CLAIMED = re.compile(rf"(?:{claimcheck.NUMBER_PATTERN})<!--claim:([^>]*)-->")


def shown(doc: str) -> list[str]:
    """The lines of a rendered document, with each claim written {KEY} in place of its value."""
    text = (REPO / doc).read_text(encoding="utf-8")
    return [CLAIMED.sub(r"{\1}", line) for line in text.splitlines()]


def test_the_sentence_is_in_the_readme() -> None:
    assert any(SENTENCE in line for line in shown("README.md"))


def test_the_null_is_the_allowlisted_value() -> None:
    entries, problems = claimcheck.load_allowlist(REPO / claimcheck.ALLOWLIST)
    assert problems == []
    assert [float(e.number) for e in entries if e.number == "0.10"] == [H1_NULL]


def test_the_whole_interval_lies_above_the_null() -> None:
    spec, problems = report.load_spec(REPO)
    assert problems == []
    wanted = report.Spec(claims={key: spec.claims[key] for key in LOWER_ENDS})
    claims, problems = report.resolve_claims(REPO, wanted)
    assert problems == []
    assert {key: float(claims[key].raw) > H1_NULL for key in LOWER_ENDS} == dict.fromkeys(
        LOWER_ENDS, True
    )
