"""tools/doctor.py on a python3 too old for graderproof.

`make doctor` runs doctor on the system python3, before `make setup` (D50), so it may
meet a Python older than 3.11, which has no tomllib.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

DOCTOR = Path(__file__).resolve().parent.parent / "tools" / "doctor.py"

# Run doctor as a script with tomllib unimportable, as it is on Python 3.10 and older.
WITHOUT_TOMLLIB = (
    "import runpy, sys\n"
    "sys.modules['tomllib'] = None\n"
    "sys.argv = sys.argv[1:]\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


def test_doctor_without_tomllib_names_the_python_it_needs(tmp_path: Path) -> None:
    """One line naming Python 3.11, no traceback, a failing exit code, and nothing written."""
    report = tmp_path / "doctor.json"
    proc = subprocess.run(
        [sys.executable, "-c", WITHOUT_TOMLLIB, str(DOCTOR), "--json", str(report)],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
        timeout=120,
    )
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert len(proc.stderr.splitlines()) == 1, proc.stderr
    assert "Python 3.11 or later" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not report.exists()


def test_doctor_parses_on_an_old_python() -> None:
    """The guard helps only if an old python3 can compile doctor.py and reach it."""
    ast.parse(DOCTOR.read_text(), filename=str(DOCTOR), feature_version=(3, 8))
