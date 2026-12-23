# Contributing

## Setup

```bash
make setup      # uv sync --locked (Python 3.11 or later; CI runs 3.11 and 3.12)
make ci         # lint, typecheck, test, offline demo
make preflight  # every step CI runs, including the integrity checks; run before pushing
make verify     # recompute the headline numbers from banked rows
```

Auditing third-party code needs Linux with bubblewrap (`sudo apt-get install bubblewrap`). `python3 tools/doctor.py` reports what this machine can run without changing any file.

## Where to extend graderproof

- **A benchmark adapter** converts a suite into the [task format](docs/TASK_FORMAT.md) from a pinned commit. Copy the shape of `src/graderproof/adapters/humaneval.py` (a converter plus a grader that calls the benchmark's own grading code), record the source, license, and retrieval date in `docs/DATA.md`, write a contract test that checks your grader against the upstream harness on recorded fixtures (see `tests/contract/`), and document the adapter in `docs/adapters/`. Mark converted tasks `third_party = true`.
- **A mutation or metamorphic operator** lives in `src/graderproof/variants/` (`violating.py` for edits that should break a stated requirement, `preserving.py` for edits the task text leaves free). An operator only proposes: a variant counts only after both validators agree, so add tests for the edits it makes and for the requirement it is meant to break or keep.
- **A requirement check** lives in `src/graderproof/spec.py`; a check must be evaluable on any outcome without raising.

## If you find a weakness in a real benchmark's grader

Do not post the failing variant or its witness publicly while the benchmark is unpatched. Report it to the benchmark's maintainers first, or to this repository's maintainer through GitHub's private vulnerability reporting. graderproof's own findings follow the same rule ([Responsible disclosure](README.md#responsible-disclosure)).

## Rules that every change must keep

- **Numbers come from artifacts.** Every result number in README.md, docs/REPORT.md, cards, figures, and tables is produced by a committed script from a banked artifact under `artifacts/`. Edit `docs/templates/`, not the rendered files; `make report` renders them, and `make claimcheck` and `make freshness` enforce this.
- **Preregister before confirmatory runs.** Hypotheses, thresholds, sample sizes, and exclusions go in `prereg/NNNN-*.md` and are committed before any confirmatory data exists. A frozen preregistration is never edited; changes are new, dated amendment files.
- **Evidence for every flag.** A variant counts in a headline number only with two agreeing, independent validations and a witness derived from the task text, never from the grader.
- **Sandbox all third-party code.** Graders, task repositories, and agents run only inside the sandbox backends ([SECURITY.md](SECURITY.md)).
- **Responsible disclosure.** Task-level details for unpatched third-party tasks stay in `private/` (git-ignored).
- **Plain writing.** Precise, scoped claims, no hype words, no em dashes (`make lint` checks both).
- **Types and tests.** `mypy --strict` clean, `ruff` clean, and a test for every public function.

## Checks

`make ship-check` runs the full Definition of Done (fourteen gates) on a fresh clone in about five minutes; on a public clone G14 cannot pass, because it verifies published rows against private originals withheld by design. `python tools/ship_check.py --fast` is a quicker development check whose result does not count.
