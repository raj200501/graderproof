# graderproof make targets (docs/BUILD_BRIEF.md section 10.1 step 7).
# Tools run in the project environment that `make setup` creates (uv run), so they get
# Python 3.11+ and the graderproof package whatever the system python3 is. doctor runs on
# the system python3 (SYSTEM_PY) because it is meant to work before `make setup`.

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV ?= uv
RUN := $(UV) run --frozen
PY ?= $(RUN) python
SYSTEM_PY ?= python3

.PHONY: help setup doctor test lint typecheck ci preflight demo verify replay-e0 prereg-verify claimcheck \
	freshness citecheck secrets-scan budget review report reproduce ship-check

help: ## list targets
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/'

setup: ## create the dev environment from uv.lock
	$(UV) sync --locked

doctor: ## detect Docker, GPU, RAM, disk, claude CLI, local models, sandboxes, free tiers
	$(SYSTEM_PY) tools/doctor.py --apply-caps --json runs/doctor/latest.json

test: ## pytest with line coverage (coverage.json, junit.xml)
	$(RUN) pytest -q --cov --cov-report=term --cov-report=json:coverage.json --junitxml=junit.xml

lint: ## ruff check, ruff format --check, no em dashes or hype words
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) python tools/style_check.py

typecheck: ## mypy --strict on the package, tools, and tests
	$(RUN) mypy --strict src/graderproof tools tests

ci: lint typecheck test demo ## lint, typecheck, test, offline demo (the main step of CI's ci job)

# Every step of both CI jobs (.github/workflows/ci.yml), on this machine's Python; a test keeps
# the two in step. `uv lock --check` stands in for CI's `uv sync --locked` (DECISIONS.md D70).
preflight: ## everything both CI jobs run; run before every push
	$(UV) lock --check
	$(MAKE) --no-print-directory ci secrets-scan
	GRADERPROOF_NO_MODEL_CALLS=1 $(MAKE) --no-print-directory claimcheck freshness prereg-verify citecheck budget
	GRADERPROOF_NO_MODEL_CALLS=1 $(PY) tools/e1_tables.py --check
	GRADERPROOF_NO_MODEL_CALLS=1 $(MAKE) --no-print-directory verify

# macOS has its own golden output: BSD wc pads its count, so one demo task's strict grader
# rejects its reference there (examples/demo/README.md, D66).
DEMO_GOLDEN := tests/golden/demo_output$(if $(filter Darwin,$(shell uname -s)),.macos,).txt

demo: ## offline demo from recorded fixtures (output must equal tests/golden/demo_output.txt)
	@GRADERPROOF_NO_MODEL_CALLS=1 $(RUN) graderproof demo --check $(DEMO_GOLDEN)

verify: ## recompute the headline numbers from banked rows and compare (offline, seconds)
	@GRADERPROOF_NO_MODEL_CALLS=1 $(PY) tools/verify.py

replay-e0: ## replay the frozen E0 audit offline from its commit and compare (about 8 min)
	tools/replay_e0.sh

prereg-verify: ## preregistration chain and ordering
	$(PY) tools/prereg.py verify

claimcheck: ## every result number traces to a banked artifact
	$(PY) tools/claimcheck.py

freshness: ## re-derive every live number
	$(PY) tools/freshness.py

citecheck: ## validate artifacts/citecheck.json offline
	$(PY) tools/citecheck.py

secrets-scan: ## scan tracked files and history for secrets
	$(PY) tools/secrets_scan.py

budget: ## cash and cap usage
	$(PY) tools/budget.py

review: ## validate and print the latest independent review
	$(PY) tools/review.py

report: ## figures and docs/REPORT.md from artifacts
	$(PY) tools/report.py

reproduce: ## regenerate every figure and table from artifacts
	$(PY) tools/report.py
	$(PY) tools/freshness.py

ship-check: ## all 14 gates on a fresh clone
	$(PY) tools/ship_check.py
