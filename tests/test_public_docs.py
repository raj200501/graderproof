"""The rendered public documents pass gate G13's document checks.

G13 runs only in ``make ship-check``; these tests run the same README and report checks in
``make test``, so a change that breaks them (a report over the word limit, a first screen
without its finding, figure, or table) fails CI at once.
"""

from __future__ import annotations

from pathlib import Path

import ship_check as sc

REPO = Path(__file__).resolve().parent.parent


def test_readme_passes_the_g13_checks() -> None:
    assert sc.readme_problems(REPO) == ""


def test_report_passes_the_g13_checks() -> None:
    assert sc.report_problems(REPO) == ""
