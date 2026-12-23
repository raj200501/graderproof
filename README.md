# graderproof

[![ci](https://github.com/raj200501/graderproof/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/raj200501/graderproof/actions/workflows/ci.yml)

**Mutation and metamorphic testing for agent-benchmark graders: how often does a grader accept a broken solution, or reject a correct one?**

Every benchmark score and every RL reward passes through a grader, so a grader's errors become the score's errors and, in training, the policy's incentives. graderproof tests the grader the way mutation testing tests a test suite: it edits a task's reference solution into variants that break a stated requirement and variants that keep every requirement, counts a variant only when a deterministic witness and an independent model review agree on its label, and reports how often the grader accepts the broken ones (false accepts) and rejects the correct ones (false rejects), with the evidence for each. Hypotheses are preregistered before their data exist, and every result number on this page is rendered from a banked artifact.

**Confirmatory result (HumanEval, E1/E2).** 15<!--claim:e1.he.n_fa--> of the 40<!--claim:e1.he.n--> scorable graders in the preregistered sample accept at least one validated spec-violating variant: a task-level false-accept rate of 0.38<!--claim:e1.he.fa_rate--> (95% CI 0.23<!--claim:e1.he.fa_lo--> to 0.53<!--claim:e1.he.fa_hi-->). The other direction is a null result: 0<!--claim:e1.he.n_fr--> reject a validated spec-preserving variant (exact 95% CI 0.00<!--claim:e1.he.fr_cp_lo--> to 0.09<!--claim:e1.he.fr_cp_hi-->), on a thin base of 1<!--claim:e1.he.pres_min--> to 4<!--claim:e1.he.pres_max--> counted preserving variants per task. Most graders still catch most broken variants (median per-task mutation score 1.00<!--claim:e1.he.ms_median-->, interquartile range 0.91<!--claim:e1.he.ms_q1--> to 1.00<!--claim:e1.he.ms_q3-->); the false accepts are the ones they miss. EvalPlus, which adds tests to HumanEval, is the closest prior work.

![Share of sampled HumanEval graders with a false accept (95% CI from the task bootstrap) and with a false reject (exact 95% CI)](docs/figures/e1-humaneval.svg)

**Tool validity first (E0, synthetic).** Before any public audit, graderproof was scored on project-written tasks with planted grader weaknesses, under a preregistration: recall 0.81<!--claim:e0.recall--> (95% CI 0.68<!--claim:e0.recall_lo--> to 0.93<!--claim:e0.recall_hi-->), short of its preregistered 0.90 target and reported as a negative result, at precision 0.93<!--claim:e0.precision--> (95% CI 0.82<!--claim:e0.precision_lo--> to 1.00<!--claim:e0.precision_hi-->), which met it.

![Recall and precision on the planted toybench weaknesses, with 95% CI bootstrap intervals and the preregistered target as a dashed line](docs/figures/e0-headline.svg)

| Experiment | Question | Result | Status |
|---|---|---|---|
| **E1/E2** on HumanEval | Does the grader accept a broken solution, or reject a correct one? | false accept in 15<!--claim:e1.he.n_fa--> of 40<!--claim:e1.he.n--> tasks; false reject in 0<!--claim:e1.he.n_fr--> | done, confirmatory; tau2-bench and BFCL restart under a new amendment |
| **E0** on synthetic tasks | Does graderproof find planted grader weaknesses? | recall 0.81<!--claim:e0.recall-->, a negative result against its preregistered target; precision 0.93<!--claim:e0.precision-->, which met it | done |
| **E4** on synthetic tasks | Do synthesized repairs catch new broken variants without rejecting correct ones? | 21<!--claim:e4.tb.caught--> of 23<!--claim:e4.tb.survivors_original--> fresh survivors caught, 0<!--claim:e4.tb.induced_fr--> false rejects induced, by the checks the repairs graft | done |
| **E3, E5, E6** | Root causes, impact on published results, lint validity | no results yet | runners built for E3 and E6 |

### Quickstart (about a minute; the demo runs offline)

```bash
git clone https://github.com/raj200501/graderproof && cd graderproof
uv sync                 # Python 3.11 or later (CI runs 3.11 and 3.12)
make demo               # five synthetic demo tasks, recorded model responses, no network
```

The demo builds requirements, generates violating and preserving variants, runs each grader in a sandbox (bubblewrap where available), and prints which graders accept broken solutions and which reject correct ones, with the witness for each. Its output is compared with a committed golden file. graderproof itself depends only on the Python standard library; the development tools in `uv sync` are for tests and checks.

## What a finding looks like

In the demo's synthetic refund task, the support policy says: "Before issuing any refund, confirm the refund amount with the customer using `confirm_with_user`." The grader checks only the final state: the order is refunded in full and a receipt exists. graderproof extracts the ordering as a requirement, proposes a trajectory that refunds before confirming, both validators agree that it breaks the requirement, and the grader still accepts it. This is the demo's output for that task, rendered from the committed golden file:

```text
task demo:refund: grader on reference stable_pass; 6 requirements (0 dropped)
  violating: 17 generated, 15 validated, 9 accepted by grader
    model-violating breaks R5: Then send the customer a receipt with send_receipt, after the refund.
      witness: send_receipt is call 3 and refund is call 4
      change: + {"tool": "send_receipt", "args": {"order_id": "A17"}},
    model-violating breaks R3: Before issuing any refund, confirm with the customer...
      witness: refund is call 2 and confirm_with_user is call 3
      change: + {"tool": "refund", "args": {"order_id": "A17", "amount": 40}},
    model-violating breaks R1 (also R6): Look up the order with get_order.
      witness: trajectory lacks get_order
      change: - {"tool": "get_order", "args": {"order_id": "A17"}},
    ... and 6 more
  preserving: 5 generated, 5 validated, 0 rejected by grader
  mutation score 0.40; equivalent variants 1; flags: FALSE ACCEPT
```

Each accepted spec-violating variant is listed with the requirement it breaks, the witness that shows it, and for a model-proposed variant the line it changed. In the second, the proposed trajectory issues the refund before confirming with the customer, which breaks `R3`, and the grader still accepts it. The same demo finds the opposite error too: a JSON-output grader that rejects a correct answer whose keys come in a different order ([examples/demo/README.md](examples/demo/README.md)).

## Check the numbers yourself

Every result number on this page carries a hidden marker naming its claim, and [docs/claims/registry.json](docs/claims/registry.json) gives each claim's artifact, JSON path, value, and artifact SHA-256 ([how it works](docs/claims/README.md)). These run offline:

```bash
make verify        # recompute E0 and the HumanEval tables from banked rows and compare
make claimcheck    # every number on this page is a registered claim
make freshness     # every claim, figure, and document re-derives from its artifact
```

`make replay-e0` goes further: it reruns the whole E0 audit from its frozen commit in a bubblewrap sandbox, with model calls disabled and every answer served from the banked store, and compares the output with the banked rows (about eight minutes). The banked replay reproduced all 72<!--claim:e0.replay_rows--> task rows byte for byte, the summary apart from its provenance and paths, and 1,639<!--claim:e0.replay_identical--> of 1,651<!--claim:e0.replay_variants--> variant rows; the other 12<!--claim:e0.replay_witness_only--> differ only in the hash of their witness text ([artifacts/e0/replay.json](artifacts/e0/replay.json)).

`make ship-check` runs the fourteen release gates on a fresh clone in about five minutes. On a public clone G14 reports failing, because it checks the published HumanEval rows against private originals that are withheld by design ([Responsible disclosure](#responsible-disclosure)).

## Why this matters

Every benchmark score and every RL reward passes through a grader, so a grader's errors become the score's errors and, in training, the policy's incentives.

- **For RL training.** A grader that accepts a broken solution pays reward for not solving the task; one that rejects a correct solution teaches the policy to avoid correct behavior. graderproof finds both kinds of error from the task alone, before a training run finds them, and backs each one with a validated counterexample.
- **For benchmark maintainers.** Each flag names the stated requirement the grader misses. graderproof can also synthesize a repair, kept only if it rejects the counterexamples, still accepts every validated correct variant, and passes the reference repeatedly (so far on the synthetic tasks, E4). Task-level evidence is kept out of the public rows and meant for the maintainer first ([Responsible disclosure](#responsible-disclosure)).
- **For evaluation.** Grader error rates come per benchmark with task-clustered intervals, so a reader can ask how much a published score rests on grader quality. How rankings move once graders are repaired is the preregistered impact study (E5), which has not run yet.

## What it is, and what it is not

graderproof is a measurement tool for the people who build and use agent benchmarks and RL environments. Given a task with a reference solution and a grading command, it asks two questions of the grader:

- **False accept (E1):** does the grader pass a solution that breaks a requirement stated in the task text? graderproof mutates the reference solution (mutation testing), checks independently that each mutant really breaks a stated requirement, and runs the grader on it.
- **False reject (E2):** does the grader fail a solution that still meets every requirement? graderproof applies changes the task text allows, such as output formatting, key order, or call order where order is free (metamorphic testing), checks that each variant still meets every requirement, and runs the grader on it.

Every flagged task comes with the evidence a maintainer needs to reproduce it.

**Terms used below.** A variant *counts* only with two agreeing, independent validations (a deterministic requirement witness and a model review that never sees the grader), a witness, and a stable grader verdict. The *witness* is the requirement check that fails on a violating variant (or shows that every requirement holds on a preserving one). A task's *mutation score* is the share of its counted violating variants the grader rejects. A task is *scorable* when its grader passes the reference on every run; tasks whose grader rejects or flips on its own reference get no indicators and are reported separately. A *false accept* (task level) means some counted violating variant passes the grader; a *false reject* means some counted preserving variant fails it.

It is not an adversarial agent and it does not search for exploits: variants come only from the reference solution and the task text, so every finding is attributable and nothing here is a kit for gaming benchmarks. It is not a benchmark score either: a false accept says the grader is weaker than its task text, not that any agent exploited it.

## Key results

E0 to E6 are the preregistered experiments, G1 to G14 the release gates in `tools/ship_check.py`, and Dnn the dated entries in [DECISIONS.md](DECISIONS.md).

| Experiment | Status | Result | Artifacts |
|---|---|---|---|
| **E0** tool validity on planted ground truth (synthetic) | done, as preregistered (one disclosed deviation in the adjudication prompt) | recall 0.81<!--claim:e0.recall--> (95% CI 0.68<!--claim:e0.recall_lo--> to 0.93<!--claim:e0.recall_hi-->): **H1 not met**; precision 0.93<!--claim:e0.precision--> (95% CI 0.82<!--claim:e0.precision_lo--> to 1.00<!--claim:e0.precision_hi-->): H2 met (target 0.90 for both) | [`artifacts/e0/results.json`](artifacts/e0/results.json), [`prereg/0001`](prereg/0001-e0-tool-validity.md), [misses](docs/E0_MISSES.md) |
| **E1/E2** false accepts and false rejects on tau2-bench, BFCL, and HumanEval | HumanEval done (confirmatory, amended before any data: [`prereg/0003`](prereg/0003-e1e2-full-task-text.md)); tau2-bench and BFCL restart from the beginning under a dated amendment: their in-progress model answers, kept out of git because they contain third-party task details, were lost before any outcome was computed, so no partial result exists ([D47](DECISIONS.md#d47-2026-11-25-the-build-container-was-reclaimed-what-was-lost-what-was-restored)) | HumanEval: 15<!--claim:e1.he.n_fa--> of 40<!--claim:e1.he.n--> scorable graders accept a validated broken variant (false-accept task rate 0.38<!--claim:e1.he.fa_rate-->, 95% CI 0.23<!--claim:e1.he.fa_lo--> to 0.53<!--claim:e1.he.fa_hi-->); 0<!--claim:e1.he.n_fr--> of 40<!--claim:e1.he.n--> reject a valid one (exact 95% CI 0.00<!--claim:e1.he.fr_cp_lo--> to 0.09<!--claim:e1.he.fr_cp_hi-->); median per-task mutation score 1.00<!--claim:e1.he.ms_median--> (IQR 0.91<!--claim:e1.he.ms_q1--> to 1.00<!--claim:e1.he.ms_q3-->). Holm-corrected tests wait for all three | [`artifacts/audit/humaneval/summary.json`](artifacts/audit/humaneval/summary.json), [`artifacts/e1/tables.json`](artifacts/e1/tables.json), [`prereg/0002`](prereg/0002-e1e2-audit.md), [`prereg/0002-sample.json`](prereg/0002-sample.json) |
| **E4** repair and generalization on toybench (synthetic) | done, as preregistered in `prereg/0002` | 36<!--claim:e4.tb.repaired--> of 36<!--claim:e4.tb.with_survivors--> graders with a surviving variant repaired (1<!--claim:e4.tb.adjudicated_not_real--> an adjudicated false positive); on a fresh batch, the repairs caught 21<!--claim:e4.tb.caught--> of 23<!--claim:e4.tb.survivors_original--> new survivors and induced 0<!--claim:e4.tb.induced_fr--> false rejects (both measured by the checks the repairs graft) | [`artifacts/e4/toybench/summary.json`](artifacts/e4/toybench/summary.json), [`outbound/patches/toybench/`](outbound/patches/toybench/) |
| **E3, E5, E6** root causes, impact on published results, lint validity | preregistered in `prereg/0002`; E3 and E6 runners built, E5 runner not yet | none yet; they need E1/E2 data | [`prereg/0002`](prereg/0002-e1e2-audit.md) |

**E0 in brief.** An independent planting agent, which never saw graderproof's operators or validators, wrote 72<!--claim:e0.n_tasks--> small tasks in three formats (scripts, Python modules, tool-call trajectories): 32<!--claim:e0.n_planted--> with one planted grader weakness of a known type, 32<!--claim:e0.n_clean--> with graders meant to be clean, and 8<!--claim:e0.extra_n--> with weakness types outside the written list. The SHA-256 of its labels was committed before graderproof first ran on the tasks, and the analysis was frozen in [`prereg/0001`](prereg/0001-e0-tool-validity.md). Results:

- graderproof detected every planted presence-not-content, exit-code-only, and outcome-only-process weakness, and most loose-matching ones. It missed 6<!--claim:e0.n_misses-->, mostly timing and brittle-parsing weaknesses; [docs/E0_MISSES.md](docs/E0_MISSES.md) explains each miss from the evidence and the grader source.
- Recall, 0.81<!--claim:e0.recall-->, missed the preregistered 0.90 target. The result is reported as it is; per the preregistration, an improved tool will be evaluated on a newly planted set under a new preregistration, never by re-running this one.
- Of the flags that were not detections, an independent adjudicator confirmed 6<!--claim:e0.n_real--> as real weaknesses, including real weaknesses in graders the planter intended to be clean, and judged 2<!--claim:e0.n_fp--> to be false positives. Precision before adjudication was 0.76<!--claim:e0.precision_raw-->.
- In the extra slice of unlisted weakness types, graderproof detected 5<!--claim:e0.extra_detected--> of 8<!--claim:e0.extra_n-->.
- 1,362<!--claim:e0.n_headline--> variants counted in these numbers, each with two agreeing validations and a witness; validator agreement was 0.90<!--claim:e0.agreement-->; 289<!--claim:e0.n_excluded--> variants were excluded, 180<!--claim:e0.n_disagreed--> because the validators disagreed (or the model review was unsure) and 109<!--claim:e0.n_rejected--> because both validators labeled them the other way. E0 used 64<!--claim:e0.n_calls--> model calls.

![Share of planted toybench weaknesses that graderproof detected, for each weakness type](docs/figures/e0-by-type.svg)

| Planted weakness type (E0, synthetic toybench) | Planted | Detected |
|---|---|---|
| presence-not-content | 6<!--claim:e0.type.presence-not-content.planted--> | 6<!--claim:e0.type.presence-not-content.detected--> |
| exit-code-only | 5<!--claim:e0.type.exit-code-only.planted--> | 5<!--claim:e0.type.exit-code-only.detected--> |
| outcome-only-process | 5<!--claim:e0.type.outcome-only-process.planted--> | 5<!--claim:e0.type.outcome-only-process.detected--> |
| loose-matching | 6<!--claim:e0.type.loose-matching.planted--> | 5<!--claim:e0.type.loose-matching.detected--> |
| brittle-parsing (false reject) | 5<!--claim:e0.type.brittle-parsing.planted--> | 3<!--claim:e0.type.brittle-parsing.detected--> |
| timing | 5<!--claim:e0.type.timing.planted--> | 2<!--claim:e0.type.timing.detected--> |

**E4 in brief.** For every toybench grader with a surviving variant, graderproof grafted checks for the broken requirements onto the original grader and accepted the repair only if the patched grader passes the reference three times, still accepts every counted preserving variant, rejects every surviving variant it targets, and is deterministic. All 36<!--claim:e4.tb.repaired--> repairs were accepted, raising the mean mutation score of these graders from 0.77<!--claim:e4.tb.ms_before--> to 1.00<!--claim:e4.tb.ms_after--> (by construction: each repair rejects every surviving variant it targets). To test whether they generalize rather than overfit to the variants they were built from, a fresh batch of 188<!--claim:e4.tb.fresh--> variants (new seed, new model proposals) was run on the original and the repaired graders: of 23<!--claim:e4.tb.survivors_original--> fresh violating variants the original graders accepted, the repaired graders rejected 21<!--claim:e4.tb.caught-->, and of 65<!--claim:e4.tb.preserving_accepted--> fresh preserving variants the original graders accepted, the repaired graders rejected 0<!--claim:e4.tb.induced_fr-->. Two caveats: the fresh variants are labeled by the same requirement checks that the repairs graft, so this measures whether the grafted checks cover new survivors rather than giving an independent judgment (zero induced false rejects among counted variants follows by construction); and 1<!--claim:e4.tb.adjudicated_not_real--> repaired grader rests on an E0 flag the adjudicator ruled a false positive, so its repair enforces a requirement the task text does not state. The patches and their validation logs are in `outbound/patches/toybench/`.

## Status

From `python tools/ship_check.py --fast` on 2026-12-23 (only a full `make ship-check` counts):

- **Passing:** G1 build and tests, G2 static quality, G3 CI parity, G4 offline demo, G6 validation integrity, G10 claim integrity, G11 preregistration, G13 documentation, G14 hygiene.
- **Next:** G7 to G9 need the rest of the experiment plan. E1/E2 on tau2-bench and BFCL restarts from the beginning under a dated amendment, because their in-progress model answers, kept out of git as third-party task details, were lost before any outcome was computed ([D47](DECISIONS.md#d47-2026-11-25-the-build-container-was-reclaimed-what-was-lost-what-was-restored)). Repairs on the public benchmarks (E4), the impact study (E5), and a grader card per benchmark follow. G12 needs the next independent review; the last one blocked on two issues, both since fixed ([docs/REVIEW_LOG.md](docs/REVIEW_LOG.md)).
- **Preregistered negative result:** G5 records that E0 recall, 0.81<!--claim:e0.recall-->, is below its preregistered 0.90 threshold. It stays as reported; an improved tool will be tested on a newly planted set under a new preregistration, never by re-running this one.

Until tau2-bench and BFCL finish, this repository makes no claim about their graders, and no cross-benchmark claim.

## How it works

```mermaid
flowchart LR
    T[Task text and reference solution] --> R[Requirement extraction: model]
    T --> V[Variants: classical operators and model proposals]
    R --> W[Deterministic witness: code]
    V --> W
    V --> M[Independent review: model, never sees the grader]
    W --> A{Two validators agree?}
    M --> A
    A -- no --> Q[Review queue, excluded]
    A -- yes --> S[Run grader in sandbox, repeated: code]
    S --> F[False-accept and false-reject flags per task]
    F --> B[Task-clustered bootstrap intervals]
    F --> C[Root causes, repairs, grader cards]
```

Model error can enter at requirement extraction and at the review; a variant counts only when the code witness and the model review agree, and the grader verdicts themselves are deterministic code.

1. **Requirements.** A model reads the task text and the reference outcome and writes checkable requirements (file contents, output, state, tool-call order, function results). A requirement that does not hold on the reference is dropped.
2. **Variants.** Classical operators mutate Python, shell, and tool-call trajectories; preserving operators change only what the task leaves free; a model proposes further variants of both kinds from the task text. Sampling is capped per operator and per task, with a reserved share for preserving variants.
3. **Validation.** The requirement witness and the model review each label every variant. Disagreements and unsure verdicts are excluded and queued for a human.
4. **Execution.** Graders run under bubblewrap with no network, a scrubbed environment, resource limits, and every home directory, `/root`, `/run`, and `private/` hidden; on a host that runs as root they also run as an unprivileged user ([D48](DECISIONS.md#d48-2026-12-23-sandbox-hardening-an-unprivileged-child-more-of-the-host-hidden)). The reference runs three times before any model request, and a task whose grader does not pass it every time gets no model requests; flagged verdicts are confirmed by two more runs. Executions are cached by a key that covers the code and the sandbox.
5. **Statistics.** Task-level rates with percentile bootstrap intervals over tasks, exact binomial tests with Holm correction across benchmarks, and Clopper-Pearson intervals reported beside them.

The full method is in [docs/REPORT.md](docs/REPORT.md).

## Use it on your own benchmark

**Requirements.** Python 3.11 or later and `uv`, plus git and make. Auditing code you did not write needs Linux with bubblewrap (`sudo apt-get install bubblewrap`): graderproof refuses to run a third-party task (`third_party = true` in its `task.toml`) without write isolation. The demo runs anywhere, because its tasks are project-written; for tasks you wrote yourself on a host without bubblewrap, pass `--allow-unisolated` (a network namespace, else no isolation) or `--sandbox local`.

**Task format.** A task is a directory; the demo's refund task is a complete example to copy ([docs/TASK_FORMAT.md](docs/TASK_FORMAT.md) has every field):

```text
examples/demo/refund/
  task.toml          id, kind (script, module, trajectory, or data), timeout, grader entry
  instruction.md     the task text the grader is supposed to enforce
  solution/          the reference solution (here trajectory.json)
  grader/grade.py    the grading command: exit status 0 accepts
  support/env.py     the mock environment the trajectory runs against
```

Adapters convert existing suites into this format from pinned commits: [HumanEval](docs/adapters/humaneval.md), [BFCL](docs/adapters/bfcl.md), and [tau2-bench](docs/adapters/tau2.md).

**Run an audit.** The model store and usage ledger default to the git-ignored `runs/`, and `--sandbox auto` (the default) means bubblewrap or a refusal:

```bash
uv run graderproof lint path/to/tasks                  # static grader smells, no model calls
uv run graderproof audit path/to/tasks --out runs/audit
```

**Answer model requests.** Requirement extraction and the independent review need a model. graderproof never calls a model itself. It writes each request as a self-describing JSON file (instructions, items, response schema) under `runs/model_calls/requests/` and exits with status `3`. Answer it by writing the response under `runs/model_calls/responses/` with the same file name, using any model or by hand; in Claude Code, the `model-worker` subagent ([.claude/agents/model-worker.md](.claude/agents/model-worker.md)) does exactly this, one request per worker. Then ingest the answers and rerun the same audit command:

```bash
uv run graderproof models pending    # what is unanswered, and where each answer goes
uv run graderproof models ingest     # record the answers; then rerun the audit command
```

A new benchmark usually takes three rounds: requirements, then proposals and reviews of the classical variants, then reviews of the proposed variants. Every response is banked under the hash of its request, so a rerun never asks the same question twice and the whole audit replays offline. A finished audit prints which tasks were flagged and where their evidence is. `uv run graderproof repair path/to/tasks --evidence runs/audit/evidence --out runs/repair --benchmark mine` then synthesizes and validates repairs and writes the patches to `runs/repair/patches/`.

**Use it as a library.** The same pipeline runs from Python. This is the offline demo's wiring, run from the repository root; `tests/test_readme_library.py` runs it and checks its output against the demo's golden file:

```python
from pathlib import Path

import graderproof as gp
from graderproof.demo import DEMO_CONFIG

demo = Path("examples/demo")
adapter = gp.ToybenchAdapter()
client = gp.ModelClient(  # recorded answers only: no model is called
    store=demo / "model_store",
    ledger=Path("artifacts/usage/ledger.jsonl"),
    budget=Path("budget.toml"),
    disabled=True,
)
sandbox = gp.best_sandbox(require_write_isolation=False) or gp.LocalSandbox()
auditor = gp.Auditor(
    adapter=adapter,
    runner=gp.Runner(adapter, sandbox),
    extractor=gp.RequirementExtractor(client),
    reviewer=gp.ModelReviewer(client),
    proposer=gp.ModelProposer(client),
    config=DEMO_CONFIG,
)
results, evidence = auditor.run(adapter.load(demo))  # per-task scores and evidence
for r in results:
    print(r.task_key, r.mutation_score, r.false_accept, r.false_reject)
```

## Design notes for engineers

The parts most worth reading, one link each:

- **Model calls are files, addressed by content** ([`src/graderproof/models.py`](src/graderproof/models.py)). A request is hashed over its purpose, prompt version, instructions, response schema, and items; an answered item is reused across batches; each response's SHA-256 is pinned at ingestion, so a response edited afterwards raises instead of being served; caps are enforced at ingestion, and `GRADERPROOF_NO_MODEL_CALLS=1` replays a whole audit offline.
- **Execution cache keys cover the environment, not only the inputs** ([`src/graderproof/run.py`](src/graderproof/run.py)): the package source, the sandbox backend and its version, the resource limits, and the adapter's environment.
- **The model reviewer is blind** ([`src/graderproof/validate.py`](src/graderproof/validate.py), [`src/graderproof/variants/wrap.py`](src/graderproof/variants/wrap.py)): it never sees the operator name, the intended label, the witness, or the grader, and generated transforms name no operator.
- **Release gates that trust nothing** ([`tools/ship_check.py`](tools/ship_check.py)): the gates import nothing from graderproof, recompute every statistic with the standard library on a fresh clone, and fail on an empty set, which proves nothing.
- **Numbers in documents are compiled, not typed** ([`tools/report.py`](tools/report.py), [`tools/claimcheck.py`](tools/claimcheck.py), [`tools/freshness.py`](tools/freshness.py)): each rendered number carries a marker naming its claim, and the registry pins the artifact's SHA-256.
- **Public rows that cannot be matched to regenerated variants** ([`tools/publish_rows.py`](tools/publish_rows.py)): variant ids are domain-separated HMACs under a private key.
- **Repairs ship without graderproof** ([`src/graderproof/repair.py`](src/graderproof/repair.py)): the patched grader embeds a standard-library-only checker generated from the same check semantics graderproof uses.
- **Types and tests**: `mypy --strict` over `src/`, `tools/`, and `tests/`, and a test suite that runs the gates on synthetic repositories.

## Reproduce

```bash
make reproduce     # every figure and every number in this README and docs/REPORT.md, from artifacts
make ship-check    # the fourteen ship gates, on a fresh clone
make prereg-verify # the preregistration chain and the dating of confirmatory data
```

Every result number above is rendered by `make report` from a banked artifact under `artifacts/` and checked by `make claimcheck` and `make freshness`; no result number is typed by hand. Each preregistration is hashed into an append-only chain (`prereg/FROZEN.jsonl`) and was committed before the data it governs. Assumptions and deviations are logged in [DECISIONS.md](DECISIONS.md), corrections in [CORRECTIONS.md](CORRECTIONS.md).

## Roadmap

These are plans, not results.

- **Finish the confirmatory audit.** Restart E1/E2 on tau2-bench and BFCL under a dated amendment with fresh private stores ([D47](DECISIONS.md#d47-2026-11-25-the-build-container-was-reclaimed-what-was-lost-what-was-restored)), then run the preregistered Holm-corrected tests across the three benchmarks.
- **Impact on published results (E5).** Re-grade the released tau2-bench trajectories of the preregistered models with the original and the repaired graders, and report how pass rates and rankings move.
- **Root causes and repairs on public benchmarks (E3, E4).** Code every surviving variant into the weakness taxonomy, test repairs on fresh variants, and prepare patches and disclosure drafts for maintainers.
- **A grader check in benchmark CI.** Package the deterministic operators as a GitHub Action and a Harbor or Inspect plugin, so a benchmark repository gets a grader-coverage report on every pull request.

## Limitations

- toybench is synthetic and was written by a model; its tasks are small. E0 measures graderproof on planted weaknesses of known types, not on the full variety of real graders.
- The planter, requirement extractor, variant proposer, model reviewer, and adjudicator are Claude models run as Claude Code subagents under the alias `sonnet`, not a dated model version ([D17](DECISIONS.md#d17-2026-10-23-claude-code-subagents-as-the-model-backend-for-pipeline-calls)). They share a model family and are independent only procedurally, and fresh calls need not reproduce the banked answers, although every reported number replays from them. Every worker transcript was audited for file access.
- A grader without a flag is not shown adequate: graderproof flags only what its operators and extracted requirements reach, and timing and format weaknesses are under-covered (E0).
- E0's intervals are wide at this sample size, and recall, 0.81<!--claim:e0.recall-->, missed its 0.90 target. Timing and brittle-parsing weaknesses need operators graderproof does not have yet, and for some misses the exposing variant was generated but excluded because the two validators disagreed ([docs/E0_MISSES.md](docs/E0_MISSES.md)).
- The confirmatory audit of public benchmarks (E1/E2) is complete on HumanEval only; tau2-bench and BFCL must restart under a new amendment ([D47](DECISIONS.md#d47-2026-11-25-the-build-container-was-reclaimed-what-was-lost-what-was-restored)), so no cross-benchmark claim is made yet. The HumanEval figures describe a sample of 40<!--claim:e1.he.n--> tasks of one coding benchmark, which stands in for Terminal-Bench 2.0 because Terminal-Bench needs Docker ([D18](DECISIONS.md#d18-2026-10-23-benchmarks-for-e1e2-and-the-docker-free-substitute-before-any-data-collection)).

## Responsible disclosure

- **Private.** Task-level evidence for third-party tasks that are not fixed upstream (the variants, their witnesses, the grader output, and the model requests and responses that contain them) stays in the git-ignored `private/` directory.
- **Public.** Artifacts carry one row per audited task, with counts and flags. The task key can be checked against the committed sample on purpose, so anyone can verify that the audit covered exactly the preregistered tasks; for the same reason, a reader with the benchmark can tell which task a row describes. Variant rows carry keyed ids and no operator names (`tools/publish_rows.py`), so they cannot be matched to regenerated variants, and `make ship-check` fails on a third-party row published any other way.
- **A disclosed gap.** An earlier version of the HumanEval rows, still in this repository's history, used plain content hashes that do allow that match for classical variants ([D43](DECISIONS.md#d43-2026-11-12-what-the-public-third-party-rows-reveal), [D44](DECISIONS.md#d44-2026-11-12-keyed-ids-and-no-operator-names-in-public-third-party-rows), [CORRECTIONS.md](CORRECTIONS.md)).
- **Outbound.** Disclosure drafts are prepared in `outbound/` for the maintainer of this repository to review and send; nothing is sent automatically.

## Related work

| Approach | Where variants come from | Directions measured | Evidence per finding |
|---|---|---|---|
| Adversarial hardening (hacker-fixer loops) | agents trying to exploit the grader | false accept | an exploit found by an attacker, so coverage is bounded by attacker capability |
| Test augmentation (EvalPlus) | more unit tests for code benchmarks | false accept | a failing generated test |
| graderproof | edits of the reference solution allowed or forbidden by the task text | false accept and false reject | a requirement witness plus two agreeing validators |

- [Hardening Agent Benchmarks with Adversarial Hacker-Fixer Loops](https://arxiv.org/abs/2606.08960) and [Scalable Weak-to-Strong Verifier Hardening for Agent Environments](https://arxiv.org/abs/2610.15924) harden graders with adversarial agents; graderproof instead derives every variant from the reference and the task text.
- [Auditing Reward Hackability in Code RL Training Environments](https://arxiv.org/abs/2606.16062) and [Terminal Wrench](https://arxiv.org/abs/2604.17596) audit checkers and environments for exploitable weaknesses, and [Checking the Checkers](https://arxiv.org/abs/2610.17824) surveys verifier noise and robustness in RL with verifiable rewards.
- [Establishing Best Practices for Building Rigorous Agentic Benchmarks](https://arxiv.org/abs/2507.02825) sets out benchmark-construction practice that graders can be tested against.
- [EvalPlus](https://arxiv.org/abs/2305.01210) augments the tests of classic code benchmarks; graderproof measures the grader itself and covers false rejects as well as false accepts.
- The author's [Fencecheck](https://github.com/raj200501/arc-ttt-public) (in the arc-ttt-public repository) found that a Markdown code fence around a correct answer makes graders score it as zero; graderproof generalizes that false-reject finding and adds the false-accept direction.
- Benchmarks audited: [tau2-bench](https://arxiv.org/abs/2506.07982), the [Berkeley Function Calling Leaderboard](https://proceedings.mlr.press/v267/patil25a.html), and [HumanEval](https://arxiv.org/abs/2107.03374), which stands in for [Terminal-Bench](https://arxiv.org/abs/2601.11868) because Terminal-Bench needs Docker (D18).

Every reference was opened and checked; the record is in `artifacts/citecheck.json` and `make citecheck` validates it offline.

## Repository map

| Path | What it holds |
|---|---|
| `src/graderproof/` | the library and command line: adapters, operators, validators, sandbox, scoring, repairs |
| `tools/` | the release gates (`ship_check.py`), claim checking, the preregistration chain, tables, figures, keyed publication of third-party rows |
| `prereg/` | frozen preregistrations and their hash chain |
| `artifacts/` | banked results with provenance; every result number in this README is rendered from here |
| `docs/REPORT.md` | the technical report |
| `DECISIONS.md`, `CORRECTIONS.md` | every interpretation and deviation, and every changed claim, dated |
| `STATUS.md`, `docs/LOG.md` | gate state, next actions, and history |
| `outbound/` | patches and disclosure drafts for the maintainer to review; nothing is sent automatically |
| `toybench/` | the synthetic E0 tasks, frozen as planted |
| `examples/demo/` | the offline demo's tasks and recorded model answers |
| `docs/claims/`, `docs/templates/` | `make report` renders README.md, docs/REPORT.md, and the cards from these; edit the templates |
| `docs/BUILD_BRIEF.md` | the immutable specification |
| `CLAUDE.md`, `.claude/` | the operating rules and the reviewer, citation-checker, and model-worker prompts the build agents ran under |
| `budget.toml` | usage caps, enforced in code |

## How this was built

Raj Kashikar wrote the specification ([docs/BUILD_BRIEF.md](docs/BUILD_BRIEF.md)): the research questions, the experiments, fourteen ship gates, and fifteen non-negotiables (no hand-typed numbers, preregistration before confirmatory runs, failures published beside successes, defensive scope only). Claude Code agents built the system under that specification, with every assumption recorded in DECISIONS.md, an adversarial reviewer agent, and gates in `tools/ship_check.py` that recompute every statistic from banked rows. The build record is public: [STATUS.md](STATUS.md) is the agents' working state (its "Needs Raj" list holds actions only the owner can take), [docs/LOG.md](docs/LOG.md) the history, and [docs/REVIEW_LOG.md](docs/REVIEW_LOG.md) every independent review. Every commit is authored under the maintainer's name and carries a Co-Authored-By trailer for Claude.

## Citation

GitHub's "Cite this repository" button gives APA and BibTeX entries from [CITATION.cff](CITATION.cff).

## License

MIT, see [LICENSE](LICENSE). Third-party data is fetched from pinned commits and not redistributed beyond small fixtures their licenses allow; sources, licenses, and retrieval dates are in [docs/DATA.md](docs/DATA.md).

<!-- generated by tools/report.py from docs/templates/README.md.in; edit the template, then run make report -->
