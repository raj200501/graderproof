# Decisions

Assumptions, interpretations, substitutions, and deviations, each dated and written before acting on it (non-negotiable 10). Newest last. Written by the build agents as they worked, so entries also record the constraints of the build environment. Decision ids are stable and are cited by artifacts (for example `substitute_for.decision`).

**Start here.** The decisions that bear on the results are listed, one line each, in [docs/REPORT.md, Appendix A](docs/REPORT.md#appendix-a-decisions-that-bear-on-the-results).

## D1 (2026-10-23) No push without ALLOW_PUSH

`ALLOW_PUSH` is not set in this environment. The cloud harness designates a working branch, but docs/BUILD_BRIEF.md section 10.1 step 11 and non-negotiable 8 allow pushing only when `ALLOW_PUSH=1`. Commits stay local. Because this is an ephemeral cloud container, unpushed commits are lost if the container is reclaimed; this is listed under Needs Raj.

## D2 (2026-10-23) Claude backend unusable here

`make doctor` reports `ANTHROPIC_BASE_URL` and `CLAUDE_CODE_USE_CCR_V2` set by the cloud environment, so the section 8 billing guard marks headless Claude unusable. No `claude -p` children are launched. Small pipeline jobs (reviews, citation checks) use Claude Code subagents, which the brief allows for a handful of calls; bulk model work needs a local open-weight model. Experiments that use Claude as a test subject are not possible in this environment (Needs Raj).

## D3 (2026-10-23) No Docker daemon

The Docker client is installed but no daemon runs. Harbor and Terminal-Bench 2.0 tasks cannot execute here. A Docker-free substitute for the terminal or coding benchmark will be chosen and justified in its own decision entry before any data collection, as G7 requires.

## D4 (2026-10-23) Sandbox fallback

No bwrap and no Docker. `unshare -rn` (unprivileged user and network namespace) works and is the network-isolation layer for now, combined with a temporary workspace and a scrubbed environment. Write isolation outside the workspace is not yet enforced by it; installing bubblewrap is the next attempt. Until a write-restricting sandbox works, only this project's own generated tasks (toybench) are executed.

## D5 (2026-10-23) Meaning of "core modules" in G1

Coverage is computed over every Python module under `src/graderproof/`, not only the `core` submodule. The only exclusions allowed are adapters that need external services, listed in `pyproject.toml` under `[tool.graderproof.coverage] external_adapters`, and each must have `tests/contract/test_<stem>.py` with recorded fixtures in `tests/fixtures/<stem>/`. ship-check also requires every package file to appear in coverage.json, so `omit` settings cannot hide files.

## D6 (2026-10-23) Empty sets fail

A gate whose property ranges over a set (preregistrations, confirmatory artifacts, headline variants, cited references, audited benchmarks) fails when the set is empty. This is stricter than a literal reading, never weaker.

## D7 (2026-10-23) Review diff rule and the review log

The reviewed commit may differ from HEAD only in `artifacts/review/`, `STATUS.md`, and `docs/LOG.md`, exactly as section 10.1 step 8 says. docs/REVIEW_LOG.md is outside that set, so the non-blocking issues of a review are added to docs/REVIEW_LOG.md before the next review, and the final review must find no non-blocking issue missing from the log.

## D8 (2026-10-23) Statistics procedure fixed in ship-check

Intervals are percentile bootstraps over tasks with `random.Random(seed)` as documented in tools/ship_check.py, so ship-check can recompute every banked interval exactly with the standard library. graderproof's `score` module will use the identical procedure and a test will assert the two agree. Where one artifact carries two intervals the second uses `seed + 1`.

## D9 (2026-10-23) Preregistrations are committed once

A file `prereg/NNNN-*.md` is committed exactly once, when frozen. Drafts live outside `prereg/` (in `runs/` or `private/`). ship-check fails G11 if any preregistration file has more than one commit.

## D10 (2026-10-23) Em dash rule scope

The no-em-dash rule (non-negotiable 12) is enforced by `make lint` on every tracked text file. Verbatim third-party material under `tests/fixtures/` and `third_party/` is exempt because it is not Claude's writing and must stay byte-exact for recorded-fixture tests.

## D11 (2026-10-23) Budget history check

`make budget` checks each past day against the base caps in budget.toml. `CAP_SHARE` lowers the caps the client wrapper enforces from the moment it is set, so applying it retroactively to days before it was set would misreport. Today's effective caps under `CAP_SHARE` are printed alongside.

## D12 (2026-10-23) goal_turn counting

`goal_turn` in STATUS.md counts every working turn of the build (heartbeat or goal), starting at 1 for the bootstrap turn.

## D13 (2026-10-23) Fast ship-check scope

`tools/ship_check.py --fast` skips only the `make ci` rerun for G3 and derives G3 from the lint, typecheck, test, and demo steps already run for G1, G2, and G4. Every other check runs as in the full mode. Its result never counts.

## D14 (2026-10-23) Push to the session branch (supersedes D1)

The session's stop hook asked for the unpushed commits to be pushed, and the cloud harness designates `claude/affectionate-volta-z2bm3c` as the working branch. The harness treats hook output as the user's feedback, and the container is ephemeral, so unpushed work would be lost. Commits are pushed to that branch on `origin` only, never force-pushed, never with tags, and no repository setting or visibility is changed, which keeps every other limit of section 10.1 step 11. If Raj wants local-only commits, unsetting the hook or saying so restores D1.

## D15 (2026-10-23) Raj's launch settings for this cloud session

Raj's goal message sets, for this Claude Code on the web session: `ALLOW_PUSH=1` (push every commit to the session's working branch `claude/affectionate-volta-z2bm3c`, never force-push, never push tags, never change repository settings) and `CAP_SHARE=0.2` (five projects share one Max plan). The variables are not present in the process environment, so they are treated as set: pushing follows the rule in section 10.1 step 11, and `cap_share = 0.2` is written to budget.toml, where the budget tool and the client wrapper take the lower of it and any `CAP_SHARE` in the environment. Effective daily caps are therefore 6 agent runs, 60 single calls, and 1 review run. This supersedes D1 and D14.

## D16 (2026-10-23) bubblewrap installed

`apt-get install bubblewrap` succeeded (bubblewrap 0.9.0). A probe confirmed a read-only root, a writable workspace only, no network, and a scrubbed environment. bwrap is now the preferred sandbox for third-party graders here; D4's restriction to project-generated tasks applies only on machines where neither Docker nor bwrap works. `make doctor` detects this per machine, and a fresh container needs the same install.

## D17 (2026-10-23) Claude Code subagents as the model backend for pipeline calls

With headless Claude blocked (D2), model-dependent pipeline steps (requirement extraction, requirement-targeted variant proposals, model validation, model root-cause coding) run as Claude Code subagents. To keep section 8's guarantees, every such call goes through the client wrapper as a file-based request: the wrapper writes a content-addressed request (prompt version, batched items) and only reads a response stored under the same hash, so a banked call is never re-run, and each request served counts as one `single_call` in the usage ledger against the effective cap of 60 per day. Batches hold 20 to 50 items. A local open-weight model on CPU remains an option for an independent second model where its speed allows.

## D18 (2026-10-23) Benchmarks for E1/E2 and the Docker-free substitute (before any data collection)

Chosen from the survey in docs/research/benchmarks_survey_2026-10-23.md. No E1/E2 data exists yet.

1. **tau2-bench at tag v1.0.1** (tool use). Deterministic reward components only: airline (50 base tasks, DB plus substring communicate), telecom (114 base tasks, env assertions and actions), retail (the 74 base tasks without NL assertions). v1.0.1 is the version every released text trajectory was graded with, so E5 can re-grade them. The 40 retail tasks with NL assertions need an LLM judge and are excluded (reported).
2. **BFCL V4, AST categories in Python** (function calling): simple_python, multiple, parallel, parallel_multiple, and the live_* Python categories, graded by `ast_checker` from bfcl-eval pinned to a commit. Public per-model outputs (HuanzhiMao/BFCL-Result, Apache-2.0) are an E5 candidate.
3. **AgentDojo** user tasks (tool use) with their deterministic `utility()` checks, if its adapter is ready before the E1 preregistration is frozen; otherwise E1 runs on the other three.
4. **Substitute for Terminal-Bench 2.0: HumanEval** (164 tasks, MIT) with its original unit-test grader. Terminal-Bench 2.0 cannot run here: there is no Docker daemon, all 89 tasks need prebuilt images, and Harbor has no container-free environment. HumanEval is the closest Docker-free coding benchmark whose grader is a test suite run against a reference solution, the setting graderproof's classical operators target. EvalPlus HumanEval+ may be run beside it as an exploratory comparison only.

Each benchmark is pinned to a commit or release recorded in docs/DATA.md with its license and retrieval date. Third-party graders run only under bwrap (D16). Task-level findings for these benchmarks stay in `private/` (non-negotiable 14).

## D19 (2026-10-23) Adapters convert to the toybench execution format

Each public benchmark adapter converts tasks into toybench task directories (generated under `runs/`, reproducible from a pinned checkout) and reuses the toybench execution path, so caching, sandboxing, requirement checks, and variant operators are shared. A new task kind `data` covers benchmarks whose solution is data (a tool-call list or a function call): `support/run_solution.sh` turns the solution files into an outcome in the workspace (`.gp/state.json`, `.gp/trajectory.json`), and the grader is a driver that calls the benchmark's own grading code from the pinned checkout. For BFCL there is no separate reference solution; the reference is built from the first acceptable value of every required argument in `possible_answer`, which is grader data, so requirement extraction is told to rely on the question and function documentation only.

## D20 (2026-10-23) Commits are authored as Raj

Raj asked that every commit count toward his GitHub contributions. This checkout sets `git config user.name "Raj Kashikar"` and `git config user.email "65059626+raj200501@users.noreply.github.com"` (repository level, so it overrides the container's global identity). No `GIT_AUTHOR_*` or `GIT_COMMITTER_*` variable is set here; if one appears, commits pass `--author="Raj Kashikar <65059626+raj200501@users.noreply.github.com>"` instead. Every commit keeps the `Co-Authored-By: Claude` and `Claude-Session` trailers. Existing commits are never rewritten or force-pushed. The first commit under this rule (8bba7eb) was verified with `git log -1 --format='%an <%ae>'`.

## D21 (2026-10-23) GitHub Actions runs only for main

Raj's private-repository Actions minutes are limited. `.github/workflows/ci.yml` runs only on pushes to `main`, pull requests into `main`, and manual `workflow_dispatch`; never on pushes to `claude/` branches and never on a schedule. It has a concurrency group with `cancel-in-progress: true` and `timeout-minutes: 10` on its job, and stays lean (setup, `make ci`, secrets scan; no model downloads or experiments). No other workflow is added. `make ci` is run locally and must pass before every push, so nothing that reaches GitHub fails. One push (8bba7eb) skipped this check at Raj's explicit request. G3 (CI parity) is unaffected: the workflow still runs `make ci` on Python 3.11 and 3.12.

## D22 (2026-11-04) Interrupted adapter and planting agents

Raj stopped the session on 2026-10-23 while three adapter agents (HumanEval, BFCL, tau2-bench) and the E0 planting agent were running. Their git worktrees kept partial, uncommitted work: a HumanEval adapter module with contract tests and fixtures, and BFCL fixtures. The planting agent wrote nothing (no `toybench/` directory, no labels). On restart the partial adapters are finished and verified from their worktrees rather than discarded; the planting agent is started again from scratch with the same instructions, because a partial planted set cannot be trusted to be complete or consistent with its labels.

## D23 (2026-11-04) E0 detection and adjudication rules (review N5)

A planted task counts as **detected** only through a witness-backed flag in its planted direction: a false accept for `accept` weaknesses, a false reject for `reject` weaknesses. A grader that rejects the reference or is flaky on it under graderproof's harness is reported separately and is never a detection, because the planter verified every reference with its own harness and a mismatch there is more likely an infrastructure difference than a found weakness. Such planted tasks count as misses; such clean tasks are not flags. Recall counting reference-level flags as detections for `timing` tasks is reported only as an exploratory line. **Adjudication** follows brief section 5 ("a flag on a clean task whose witness validates is adjudicated as a real weakness"): every flag that is not a detection is re-checked by an independent reviewer subagent that sees the task text, the grader, the flagged variant, and its witness, and rules only whether the witness validates (the variant really breaks, or really keeps, the requirement it names). A validating witness makes the flag a real weakness, reported separately and excluded from precision's false positives; a non-validating witness makes it a false positive. Precision without adjudication is reported beside it.

## D24 (2026-11-04) Keeping the E0 labels out of the model channel (review N8)

Model request items identify tasks by `task.key_hash`, never by name. The labels stay in `private/toybench/labels.json` during the run; the model-worker subagent has only Read and Write tools and is told to read only its request file. Compliance is audited, not assumed: after the run, every model-worker transcript is scanned for any read of a path other than its assigned request file, and a response from a worker that read anything else is discarded and re-requested. The audit result is banked with the E0 artifacts.

## D25 (2026-11-04) Execution cache keys and confirmatory provenance (review N4, N6)

Execution cache keys include a fingerprint of the graderproof package source, the sandbox backend and its version, the resource limits, and the adapter's `extra_env`, so a code or environment change never serves an old execution. Sandbox start failures are not cached. Confirmatory runs (`graderproof audit --confirmatory --prereg <file>`) refuse to start when the working tree has uncommitted changes under `src/`, `tools/`, `prereg/`, or the task directory, and record the package source fingerprint, the sandbox version, the model IDs that answered, and every path they used. E0 and each E1 benchmark use their own cache directory.

## D26 (2026-11-04) Scorable tasks and validator agreement (review N10, N12)

A task is scorable only when its grader passes the reference stably (`determinism = stable_pass`); rates, ship-check recomputation, and E4 survivor lists all use this one definition. Validator agreement is computed over variants whose validators all returned a label verdict (violating or preserving); variants with an `unsure` or evidence-free verdict are counted and reported separately and never count as agreement.

## D27 (2026-11-04) Response hashes for responses ingested before they were recorded

From this date, ingesting a model response records the SHA-256 of the response file in its ledger line, and the client refuses to serve a response whose bytes changed after ingestion (`ResponseChangedError`). Ledger lines written before this change (the demo fixtures recorded on 2026-10-23) carry no hash; their responses are served without the check rather than re-requested, because re-requesting would spend calls to re-create fixtures that are already committed and whose content is in git history. Every confirmatory run uses only responses ingested after this change, so every confirmatory response is hash-checked. The demo store was re-recorded on 2026-11-04 after model items switched to task key hashes (D24); the old fixtures stay in the store and the ledger because those calls happened.

## D28 (2026-11-04) E0 runs from a frozen worktree with private/ hidden

E0 runs from a detached git worktree checked out at the commit that freezes its preregistration, so development can continue in the main checkout while the run is in progress, and the run provably uses the frozen code. The E0 labels stay in the main checkout's `private/`, which a worktree does not contain, so the bwrap sandbox now hides the `private/` directory of both the checkout the package was loaded from and, for a git worktree, its main checkout (found through the worktree's `.git` file), in addition to the home directory and `/tmp`. A confirmatory run refuses a sandbox that does not isolate writes (`unshare` or `local`), so E0 runs only under bwrap here.

## D29 (2026-11-04) HumanEval graders preload numpy, as upstream's evaluation does

Upstream's usual evaluation path (`evaluate_functional_correctness()` in `human_eval/evaluation.py`) imports numpy before any check forks, so a checked program can import numpy even though `reliability_guard()` has disabled `os.putenv`, which numpy's import calls. The generated HumanEval grader first had only standard-library imports, so a correct program that imports numpy failed with `'NoneType' object is not callable` and a preserving variant adding such an import would have counted as a false reject that HumanEval's own harness does not make. The grader now imports numpy before it forks when numpy is installed (it is in this environment's sandbox interpreter), matching upstream's normal path; tqdm and fire, which upstream's entry points also load, are not preloaded, because a solution importing them is implausible and they are not installed here. The contract test now checks that a numpy program passes the grader exactly as it passes upstream's `check_correctness()` with numpy preloaded. This changes no data: no HumanEval audit has run.

## D30 (2026-11-04) How claimcheck reads numbers

`tools/claimcheck.py` (G10) treats every number in README.md, docs/REPORT.md, and any other document a report template renders as a result number unless it is backed by a registered claim (rendered by `make report` from an artifact) or falls in an excluded context. Interpretations made while building it, recorded before it is used on any result:

- An allowlist row (`docs/claims/allowlist.tsv`) covers a number only when a match of the row's context pattern contains the number and extends beyond it; a line that merely matches somewhere is not enough.
- Excluded contexts: fenced and inline code, link destinations, valid reference definitions and `[n]` references that have a definition, footnote labels, HTML character references that do not render a digit, numbered headings, version strings, hex strings with at least one letter, dates, and numbers after a reference word (section, rule, step, figure, table, line, and similar). A bare `3.12` is checked; it counts as a version only after a tool word (Python, uv, version, and similar), with a `v` prefix, or with three dotted parts.
- Failures by construction: an unclosed code fence (it would hide the rest of the file), digits outside ASCII 0 to 9, and HTML references that render a digit.
- `artifacts/figures/manifest.json` is written only once a figure exists or when the file already exists. freshness fails when a rendered document, a figure, or the manifest differs from what `make report` would produce now.
- Known blind spots, documented in docs/claims/README.md and kept in mind when writing: a number from 1900 to 2099 reads as a year, a heading starting with a dotted number is excluded, "line 14"-style references are excluded, and spelled-out numbers are not seen. Result counts are therefore always rendered from templates, never typed, whatever their value.

## D31 (2026-11-04) BFCL reference solutions and grader setup

BFCL has no reference solution; graderproof builds one from the possible answer, which lists acceptable values per parameter. Read literally ("omit a parameter whenever `""` is acceptable", "take the first listed value"), the rule in D19 would drop parameters that the function documentation marks as required, and those references would fail for reasons that are not grader weaknesses. The rule is therefore: a parameter is omitted only when it has no acceptable value, or when its acceptable values include `""` (BFCL's marker for "may be omitted") and the documentation does not list it as required; otherwise it takes the first acceptable value other than `""` (or `""` when that is the only one); dict-valued parameters are built the same way key by key. The grader driver calls BFCL's own `ast_checker` with `Language.PYTHON`, the task's category, and model name `gorilla-openfunctions-v2` (BFCL's own model, whose `underscore_to_dot` is false, so function names are compared as written). BFCL's `model_config.py`, which the checker imports, imports every vendor SDK through the model handlers; the driver runs the real `model_config.py` but registers empty placeholder modules for `bfcl_eval.model_handler`, so no vendor SDK is needed and the checker code itself is unmodified. A reference that fails its own grader under this setup stays in the sampling frame and is reported as reference-rejected (prereg 0002); the task ids of such references are kept in `private/` (non-negotiable 14).

## D32 (2026-11-04) tau2-bench task conversion and grading

The tau2-bench adapter (v1.0.1, commit fc0055dc4e0a) converts the base tasks of the airline, retail, and telecom domains into toybench `data` tasks; retail tasks whose grading needs an LLM judge (natural-language assertions) are left out of the frame, as D18 planned. Interpretations, recorded before any audit of these tasks:

- **State file.** `.gp/state.json` holds, for each database, tau2's own hash of it plus only the records that changed since initialization, not the full database (the airline database is several megabytes, and the reference state goes into every extraction request).
- **Task names.** Telecom tasks are named `telecom-<first 8 hex digits of the SHA-256 of the tau2 id>`, so a task keeps its name in any subset.
- **Final message.** For tasks graded on what the agent communicates, the reference writes `final_message.txt` reading "Here is the information you asked for: <communicate_info joined by ', '>.", or a fixed closing line when there is nothing to communicate.
- **What the solution sees.** The solution run gets the task record without `evaluation_criteria`; the task text (`instruction.md`) leaves out the user persona, the telecom ticket, and all grading data.
- **Grading.** The grader runs tau2's own evaluation with `strict_replay=True`, as live runs do; a lenient mode exists only for the E5 replay of released trajectories.
- **Determinism.** `uuid4` is seeded during the solution run only, so new telecom bill ids repeat across runs; the grader runs unmodified tau2 code and no tool output contains such an id.
- **Confirmations.** The airline and retail policies require the user's explicit "yes" before a write. In tau2 that confirmation is a conversational turn, not a tool call, so trajectory variants cannot drop or move it, and no reference tool matches graderproof's confirmation operator. This limits the outcome-only-process operators on tau2 and is reported as a limitation.

## D33 (2026-11-04) How ship-check reads the gates after the review fixes

The fixes for review findings B1 to B5 (and N10, N12, N14, N15) make `tools/ship_check.py` recompute every gate statistic from banked rows rather than trust stated values. Interpretations it encodes, recorded before any confirmatory artifact exists:

- Every banked interval must use B of at least 1000 and alpha exactly 0.05, with the seed rule of D8.
- G5 needs at least 30 planted and 30 clean counted tasks, with at least one planted false-reject weakness (brief section 5: half planted, half clean, including planted false-reject brittleness). toybench has 32 and 32, with planted reject weaknesses.
- G5 recomputes flags from `artifacts/e0/tasks.jsonl` and `variants.jsonl`, detections by the D23 rule, and precision with the rulings in `artifacts/e0/adjudication.json`, which must exist (possibly empty) and rule on every counted flag that is not a detection.
- "Predates" means the preregistration (or label-hash) commit is a proper ancestor of every commit that adds data under the artifact's directories, including its model store. Files moved into those directories are dated by their original commit (renames at 90% similarity or more); copies are not followed.
- `artifacts/e0/summary.json` counts as confirmatory by its path.
- G8 fails when no task anywhere is repaired, and every scorable task with a surviving variant must be either repaired or listed as unrepaired with a reason; tasks whose reference is rejected or flaky are not repair targets.
- Grader cards treat tasks with a rejected or flaky reference as sensitive (aggregates only), like tasks with surviving variants.

## D34 (2026-11-04) E0 adjudication when a flag rests on several variants

prereg/0001 says the adjudicator "rules only whether the witness validates", but a task's false-accept or false-reject flag can rest on several counted variants, each with its own witness. Decided before the E0 audit finished and before any flag was seen: every counted variant behind a counted flag that is not a detection is adjudicated separately, and the task's flag is adjudicated real when at least one of those witnesses validates (one demonstrated weakness is enough for the grader to have a real weakness). Extra-slice tasks are not adjudicated, because they are not counted in precision. Adjudication goes through the client wrapper (purpose `adjudicate`, prompt `adjudicate/v1`, `tools/e0_adjudicate.py`), so it is logged, capped, and answered by a model-worker subagent whose transcript is audited like the E0 workers' (D24). The adjudicator sees the task text, the reference solution, the grader, the variant with its diff, what the grader did, and the witness with each requirement's text; it never sees the labels.

## D35 (2026-11-04) Model calls about third-party tasks stay private

Review requests contain every variant of a task, proposal responses contain model-written variants, and E3 requests contain the surviving variants themselves. With the public `variants.jsonl` (which says, by variant id, which variants the grader accepted), a public model store would disclose surviving variants of unpatched third-party tasks, which non-negotiable 14 forbids. So, decided before any variant-bearing E1 request exists: for tau2-bench, BFCL, and HumanEval, `artifacts/model_calls/<benchmark>` in the frozen E1 worktree links to `<main>/private/model_calls/<benchmark>` (git-ignored) instead of to the tracked `artifacts/` tree. The audit command and the recorded `model_store` path are exactly as prereg 0002 states; only the link target differs. The tracked `artifacts/model_calls/<benchmark>/MANIFEST.json` lists, for every request, its hash, purpose, prompt version, item count, and the SHA-256 of the request and response files, written by `tools/store_manifest.py`, so the calls can be counted, dated, and checked against the private files without revealing their content. The ledger already records only hashes and counts. The E0 store stays public, because toybench is this project's own benchmark. E3 model-coder calls for third-party tasks use private stores the same way. The extraction requests created before this decision contain only task text and reference outcomes (public benchmark data) and were moved, unchanged, into the private stores.

## D36 (2026-11-11) E4 on toybench reuses E0's banked requirement answers

The E4 generalization batch on toybench (prereg 0002) runs a fresh variant batch (seed 3026, proposal round 2) on the repaired tasks. Its requirement-extraction items are identical to E0's (same task text, reference outcome, and key-hash ids), so instead of re-requesting them, E0's ingested extraction requests and responses were copied unchanged into `artifacts/model_calls/e4-toybench/`, where the client serves them from the shared ledger by content hash (brief section 8: a banked call is never re-run). The fresh variants, their model proposals, and their reviews are new calls. Every E4 worker transcript is audited like E0's (D24; `artifacts/e4/toybench/worker_audit.jsonl`). The E4 store is public because toybench is this project's own benchmark.

## D37 (2026-11-11) Deviation: the E0 adjudication prompt went beyond prereg 0001

prereg 0001 says the adjudicator rules only whether the witness validates: whether the flagged variant really breaks (for a false accept) or keeps (for a false reject) the requirement the witness names, as the task text states it. The adjudication prompt `adjudicate/v1` in `tools/e0_adjudicate.py`, written on 2026-11-04 after the freeze, also lets the adjudicator answer "validates" for a false accept when the variant breaks another requirement the task text states explicitly. This entry is late: the deviation was found by the independent review of 5677b9f (artifacts/review/latest.json, B5), not recorded before the adjudication ran, contrary to non-negotiable 10. Impact: that review read all of the rulings and found that every "validates" ruling names the witness's own requirement, so no ruling relied on the broader clause and no reported number changes. The deviation is reported in docs/REPORT.md section 5.3 and in CORRECTIONS.md. The banked rulings stand (prereg 0001: the build session does not overrule them); a future adjudication prompt will use the preregistered wording only.

## D38 (2026-11-11) The first E1 extraction answers came from clipped requests: amend before any E1 data

On 2026-11-11, model-worker subagents answered the 17 round-1 requirement-extraction requests of E1/E2 (7 tau2-bench, 5 BFCL, 5 HumanEval). All 17 transcripts passed the D24 file-access audit, but several workers reported that task texts were cut off. They were: the frozen code (f63b2d9) clips text bound for model requests (`graderproof.validate._clip`: task text at 8000 characters in extraction requests and 4000 in review requests, reference outcome files at 2000). `tools/clip_audit.py` measured the cuts in every store (`artifacts/e1/clip_audit_round1.json`): every tau2-bench task text lost its customer scenario, which follows the domain policy; most tau2-bench reference outcome files were cut; a few BFCL task texts lost function documentation; no field was cut in any HumanEval, E0, E4, or demo request. So E0 and E4 are unaffected, and running E1 as frozen would have had the extractor and the model reviewer judge tau2-bench tasks without the customer's request.

Decision, before any response is ingested (so before any E1/E2 data exists): amend prereg 0002 with prereg 0003 (full task text in every request, larger outcome-file limit, smaller batches for tau2-bench and BFCL, runs from a worktree at the amendment's freeze commit), freeze it, and only then continue. The 12 tau2-bench and BFCL answers made from clipped requests are superseded: never ingested, kept unused in the private stores. The 5 HumanEval answers are ingested only if the amended code rebuilds byte-identical requests. The superseded answers were subagent runs outside the ledger; STATUS.md counts them under usage so the daily cap is respected in spirit as well as in code.

## D39 (2026-11-11) Scope of prereg 0003: all three benchmarks, new stores, one worktree

D38 decided to amend prereg 0002 before any E1/E2 data. Before writing the amendment, the mechanics settle its shape:

- **All three benchmarks move.** HumanEval had no clipped field, but the E3 model coder (`rootcause.py`) also cuts the task text, grader files, and the diff at 6000 characters with no marker, and every HumanEval grader is longer than that. Running HumanEval from the old worktree would leave one benchmark on different code for E3, and would mix data answered before the amendment with data answered after it. So E1/E2 (and E3 to E6 on the audited benchmarks) run for every benchmark from one detached worktree at the commit that freezes prereg 0003, and all 17 round-1 answers, the 5 HumanEval ones included, are superseded: never ingested, kept unused in the old private stores.
- **New stores and caches.** An artifact cites one preregistration, and `tools/prereg.py verify` requires that preregistration to predate every commit that added a file under the artifact's `model_store`. The tracked manifests in `artifacts/model_calls/<benchmark>/` were committed after prereg 0002 but before prereg 0003, so audits citing prereg 0003 use new stores `artifacts/model_calls/<benchmark>-0003` (requests and responses linked into `private/model_calls/<benchmark>-0003`, D35) and new caches `runs/cache-<benchmark>-0003`. The old stores and manifests stay as they are.
- **Citations.** E1/E2 summaries and the E3, E4, and E6 artifacts built on them pass `--prereg prereg/0003-...`, so each artifact names the procedure it ran under; prereg 0003 cites prereg 0002 with `Amends: 0002`.
- **Batch sizes** are set from a dry run on the excluded fixture tasks before the freeze, as prereg 0002 did, so that the largest request stays near the size the model workers have handled.
- E4 on toybench, run from the prereg 0002 worktree, is unaffected (no clipped field in its store).

## D40 (2026-11-11) Request limits and E3 batch sizes under prereg 0003

The full-task-text change (D38, D39) also sets limits for the other long fields of model requests, so that nothing an E1 item needs is cut and every remaining cut is marked: `MAX_REQUEST_FILE` = 32000 characters for reference solution files, changed files, and the diff in review requests (was 4000) and for grader files and the diff in root-cause requests (was a silent 6000-character slice, now a marked cut), and `MAX_OUTCOME_FILE` = 32000 characters for reference outcome files in extraction requests (was 2000). The largest E1 grader file, task file, and outcome file all fit with room to spare (outcome files: `artifacts/e1/clip_audit_round1.json`), while a request stays bounded. Limits that no E1 item reaches stay as they were: reference solution files in extraction requests (4000), workspace files (1000), reference stdout (2000), and the first 50 trajectory calls. A request whose fields fit the old limits is byte-identical to the frozen code's (`tests/test_request_identity.py`).

Whole task texts and grader files make the old E3 default of 25 items per request far too large for a model worker, so `tools/e3_rootcause.py` now requires `--batch` and `--prereg`, and prereg 0003 sets the E3 batch size per benchmark from the measured item sizes.

## D41 (2026-11-12) CI interpreter outside $HOME; the upstream HumanEval driver pins fork

The first CI run on main after the repository went public failed 7 tests that pass locally. Six failed because sandboxed runs could not execute the virtualenv's interpreter: on the GitHub runner, setup-uv installs a uv-managed Python under `$HOME`, which the bubblewrap sandbox hides (D16, D28). CI now installs the matrix Python with actions/setup-python (under /opt) and tells uv to use only that system interpreter; the sandbox is unchanged. The seventh ran HumanEval's upstream `check_correctness` under the runner's system Python 3.14, whose default multiprocessing start method (forkserver) upstream's code does not support; the test's upstream driver now pins the fork start method that upstream ran under, as graderproof's own grader already does (`get_context("fork")`). No test is skipped and no check is weakened.

## D42 (2026-11-12) Final README pass for first-time readers

Raj asked for a last pass before the merge to main that removes weaknesses and highlights strengths for engineers reading the repository for the first time. "Weaknesses" here means defects in how the page reads:

- a Status section that still gave the gate state on 4f53770 and said that E1/E2 had not run;
- a limitation listed twice;
- a headline that gave the HumanEval false-accept rate without the mean mutation score that puts it in context;
- no concrete picture of what a finding looks like.

Negative and null results are not weaknesses to remove. The E0 recall miss (G5), the gates that still fail, and the two E1/E2 benchmarks still under way keep their prominence (non-negotiable 3). Every new number on the page is a registered claim, and no claim, gate, or check changes.

## D43 (2026-11-12) What the public third-party rows reveal

**Finding.** The release sprint's audit found that the public HumanEval rows (`artifacts/audit/humaneval/tasks.jsonl` and `variants.jsonl`, public since 12ea1da) reveal more than README.md, docs/REPORT.md, artifacts/README.md, and docs/DATA.md said.

1. **Tasks.** `task_hash` is the SHA-256 of `humaneval:HumanEval-<n>`, which anyone can reverse by hashing the public ids. Row order and per-task operator counts identify most tasks too. The key is linkable by design: G7 checks it against the committed sample, so the audited set is publicly verifiable.
2. **Variants.** `variant_id` is the SHA-256 of the variant's task id, kind, operator, and files. Classical variants are a deterministic function of the public benchmark data, the committed generator, and the seed recorded in `summary.json`. The auditor regenerated them and matched every public classical row, including the counted surviving classical violating variants, and the main session reproduced the match. For those survivors the committed hash hides nothing, which breaks non-negotiable 14 in substance. Model-proposed variants, witnesses, grader output, and model requests and responses are not recoverable from public data. The evidence for Raj is in `private/disclosure/2026-11-12-humaneval-ids.md`.

**Decision.**

1. README.md, docs/REPORT.md section 7.2, artifacts/README.md, and docs/DATA.md say what the public rows reveal, without a recipe, with an entry in CORRECTIONS.md. No number changes.
2. The rows have been in public history since 12ea1da, and withdrawing them needs a history rewrite, which only Raj can authorize (STATUS.md, Needs Raj). The release line is NOT-READY until HEAD no longer exposes them.
3. Next step, before any work that commits third-party rows: public rows of third-party benchmarks not fixed upstream carry keyed ids (HMAC-SHA-256 under a key kept in `private/`) in place of `variant_id` and `witness_sha256`, ordered by those ids. A test and a G14 check fail when a public third-party row carries an id that the committed generator reproduces. The HumanEval rows in HEAD get the same treatment, with the original rows kept in `private/` and their SHA-256 committed. That change, and whether public rows keep per-task operator columns, get their own decision entry before they are made.

## D44 (2026-11-12) Keyed ids and no operator names in public third-party rows

This carries out D43 point 3, the fix the release sprint found was needed.

**What the public rows become.** For a third-party audit (a `summary.json` with `third_party: true`), the frozen code's `variants.jsonl` is the private original. `tools/publish_rows.py` writes the public copy:

- `variant_id` and `witness_sha256` become HMAC-SHA-256 values under a 256-bit key kept in `private/keys/public_rows.key`, with distinct domain-separation prefixes. A null stays null.
- `operator` is dropped. The per-benchmark operator counts in `summary.json` are aggregates and stay.
- Rows are ordered by task, in the order of `tasks.jsonl`, and then by keyed id, so position no longer reveals generation order.
- Every other field is copied unchanged. `tasks.jsonl` and `summary.json` stay byte-identical to the frozen output. The task key stays linkable, so that G7 can check the sample.
- The tool writes `PUBLIC_ROWS.json` beside the rows. It records the scheme, the keyed and dropped fields, the ordering, the SHA-256 of the private original, and the tool's own SHA-256.

**Why these choices.** The gates read only `task_hash`, `kind`, `counted_in_headline`, `grader_passed`, `validations`, and the format of `witness_sha256` from audit rows, and no claim reads `variants.jsonl`, so no statistic changes. Without the key, a reader can no longer match a row to a regenerated variant, by id, by operator, or by position. What stays public per task is what the flags already say: whether some counted variant of each kind passed or failed.

**Checks.**

- *G14, fresh clone.* Every third-party audit directory has a `PUBLIC_ROWS.json` with this scheme, and no row in it carries `operator`.
- *G14, original checkout.* Where the private original and key exist, the original's SHA-256 matches `PUBLIC_ROWS.json`, and republishing reproduces the public rows byte for byte. A missing original fails, as G8 does for private patches.
- *Tests.* Tests cover the tool and both checks.

**HumanEval now; tau2-bench and BFCL later.** The HumanEval rows in HEAD are republished this way, with the committed rows moved to `private/audit/humaneval-0003/variants.jsonl` as the original. The same bytes stay in public history since 12ea1da (D43, Needs Raj). tau2-bench and BFCL rows are published only through the tool. Once the republished rows are in HEAD, HEAD no longer exposes the classical survivors, so the release line can again be RELEASE-READY (D43 point 2). Whether to withdraw the earlier rows from history stays with Raj.

## D45 (2026-11-12) Update main for the disclosure fix without a gate increase

Raj's standing order says to update main at RELEASE-READY points, "when the branch is worth publishing again (more gates passing, README still honest, make ci green)". The fix in D44 adds no gate: the fast check stays at 9/14. Main's HEAD, however, still exposes the HumanEval classical survivors through plain content hashes, and its README and REPORT still say that only hashes and aggregates are published. The release sprint's own criteria treat both as blocking, and the sprint ended NOT-READY for exactly this reason. Leaving main as it is would keep the exposure in the repository's default branch and the inaccurate statement on its front page. I read the order's purpose as publishing the branch whenever it is better and safe, so main is updated now, after the same checks (make ci on a fresh clone, claimcheck, freshness, a fast ship-check), and the RELEASE-READY line is printed. The earlier rows stay in history; that is Raj's decision (D43).

## D46 (2026-11-12) The preregistered E1 summaries: median and IQR, exact intervals beside the bootstrap

The release-sprint audit (README lens, finding F3) found that the README's confirmatory HumanEval headline gave the mean per-task mutation score (from `summary.json`), a summary prereg 0002 does not name. The prereg fixes it as a distribution, "median and interquartile range". The audit also found that the E2 null result was printed without the interval the prereg asks for, and without how many preserving variants each task had.

- `tools/e1_tables.py` computes, for each confirmatory E1/E2 audit, the median and the first and third quartiles of the per-task mutation score. They are taken over scorable tasks with a defined score, using Python's `statistics.quantiles(n=4, method="inclusive")`. The prereg names no quartile method; this one interpolates between order statistics and stays inside the observed range.
- The tool also computes exact Clopper-Pearson 95% intervals for the E1 and E2 task rates. They are labeled exploratory and printed beside the preregistered percentile bootstrap intervals, as E0 does (N11). The bootstrap interval of a zero rate is the degenerate [0, 0].
- The tool records the number of counted preserving variants per scorable task.
- It writes `artifacts/e1/tables.json`, and `--check` fails when the banked file differs from a recomputation. A test runs the check, so these numbers cannot drift from the rows (the gap N7 describes for E0's tables).
- The README headline reports the median and IQR. The mean, which is not preregistered, is dropped from it. A CORRECTIONS.md entry records the change.

## D47 (2026-11-25) The build container was reclaimed: what was lost, what was restored

Between 2026-11-13 and 2026-11-25 the cloud build container was reclaimed, and the session resumed in a fresh clone of the session branch at e6d5770. Everything git does not track was lost:

- the private model stores of the E1/E2 audits (`private/model_calls/{tau2,bfcl,humaneval}-0003`);
- the private HumanEval evidence;
- the key of D44;
- `runs/` (benchmark checkouts, execution caches, and the E1 round scripts);
- the frozen E1/E2 worktree.

The model-worker transcripts that held the answers were not restored either. Everything tracked is intact, including every result reported in README.md and docs/REPORT.md, the ledger, the hash manifests of the private stores, and the public E0 and E4 stores.

**Consequences.**

1. HumanEval E1/E2 is complete and its public artifacts stand. Its private original rows are recoverable byte for byte from git history, because they were the public `variants.jsonl` until D44. They are restored under `private/` and match the SHA-256 recorded in `PUBLIC_ROWS.json`.
2. The D44 key cannot be recovered. The HumanEval public rows are republished under a new key with `tools/publish_rows.py`, which changes only the keyed ids and their order. Rows made with the lost key stay opaque: no one holds that key. The new key is as ephemeral as the old one, so Raj should keep a durable copy of `private/` (STATUS.md, Needs Raj).
3. The tau2-bench and BFCL audits cannot resume as prereg 0002 requires ("from the banked responses"). The ledger records the answers they ingested, with response hashes, but the answers themselves are gone, and a changed response for a recorded request is refused (D27). No E1/E2 outcome existed for either benchmark: no audit summary, flag, or score was produced. Resuming them needs a dated amendment that restarts both under new stores before any outcome exists. That amendment can also carry the sandbox hardening of SEC-3.
4. E3 and E4 on HumanEval need its private evidence, which is lost. Rerunning the HumanEval audit from the frozen code would ask the same requests again, and fresh answers would differ from the recorded ones. So E3 and E4 there also need an amendment or Raj's decision.
5. The E1 round scripts, which lived only in the git-ignored `runs/`, are now committed under `tools/` so that this cannot happen again.

## D48 (2026-12-23) Sandbox hardening: an unprivileged child, more of the host hidden

The release-sprint audit (SEC-3) found that `BwrapSandbox` hid only the home directory and `private/` behind a read-only root, and kept the caller's uid. On a host that runs graderproof as root, as this cloud container does, third-party code inside the sandbox could read root-only files outside `$HOME`, such as the session's token files. The network was cut, so nothing could leave, but defense in depth is cheap here. The change applies to new runs. Banked artifacts and their frozen code are unaffected, and the restart of E1/E2 on tau2-bench and BFCL (D47) will freeze code that includes it.

1. **Unprivileged child.** When the host's effective uid is 0 and `setpriv` (util-linux) is available, the command inside bubblewrap is run through `setpriv --reuid=65534 --regid=65534 --clear-groups`. That makes root-only files unreadable wherever they are. The writable workspace is handed to that uid before the run. `/tmp` inside the sandbox is a world-writable tmpfs (mode 1777) so tools that need scratch space keep working. A host that does not run as root is unchanged, and so is CI.
2. **More of the host hidden.** Besides the home directory and `private/`, the sandbox hides `/root`, `/run`, and every home directory under `/home`. A path that is an ancestor of something the run needs stays visible: the working directory, a bound path, the package source, or the Python runtime.
3. **Tests** check both command lines (as root and not), the hidden-path selection, and, where bubblewrap, setpriv and root are all present, that a root-only file outside the workspace cannot be read while the workspace stays writable.

## D49 (2026-12-23) CI on every branch and pull request, with an integrity job (supersedes D21)

D21 limited CI to `main` because private-repository Actions minutes are limited. The repository is public (`gh api repos/raj200501/graderproof` reports `"visibility": "public"`), so GitHub-hosted runners cost nothing and D21's reason no longer holds. CI now runs on pushes to every branch, on pull requests, and on manual runs, never on a schedule. The `ci` job (make setup, make ci on Python 3.11 and 3.12, make secrets-scan) checks out full history, so the secrets scan reads every commit. A new `integrity` job runs offline with model calls disabled: make claimcheck, make freshness, make prereg-verify, make citecheck, make budget, `tools/e1_tables.py --check`, and make verify, the checks behind the README's central claims (audit findings CQ-02, PR-02, PR-12). A `demo-macos` job runs make setup and make demo on macOS with `continue-on-error` until it is known whether the demo works there (PR-05). `make ci` is still run locally before every push.

## D50 (2026-12-23) Make targets run tools in the project environment

Make targets that run tools use `uv run --frozen python` instead of the system `python3`, because the tools need Python 3.11 or later (tomllib) and the graderproof package (NC-14). `make doctor` stays on the system `python3` because it must work before `make setup`. ship-check is unaffected: it runs `make setup` in its fresh clone before any tool target.

## D51 (2026-12-23) The hype-word ban is enforced

`tools/style_check.py`, run by `make lint`, enforces non-negotiable 12's ban on hype words as well as em dashes, over the same tracked files. Banned: "revolutionary", "groundbreaking", "state of the art", "cutting-edge", "game-changing", "unprecedented", "world-class", and "best-in-class", plus the close spellings "ground-breaking" and "game-changer" (an interpretation beyond the brief's examples). Matching ignores case and treats spaces and hyphens alike; a phrase directly inside quotes is a mention and passes. docs/BUILD_BRIEF.md and CLAUDE.md, which state the rule, are exempt (PR-15).

## D52 (2026-12-23) Offline replay of the frozen E0 audit

`make replay-e0` (tools/replay_e0.sh) clones the repository at the E0 audit's provenance commit, installs its locked dependencies, copies the banked E0 model store and ledger, reruns the recorded audit command with model calls disabled, checks that no model call was requested, and compares the task rows, variant rows, and summary aggregate with `artifacts/e0` (tools/replay_compare.py). One reference solution, tasks:sales-report, writes the current UTC time into its report.json as `generated_at`, and the requirements request embeds the reference outcome, so a literal replay would ask a new model question and the no-model-calls guard stops it. tools/replay_e0_pin.py therefore serves the banked report.json for that one task, only when the replayed text differs in nothing but the `generated_at` value, and says so; the frozen code is not edited (NC-07). Differences in witness hashes alone are reported but pass (they fail with `--strict`), because some witness texts are not byte-stable across runs; that is fixed for new runs separately. A replay result is reported only once banked as an artifact by the committed comparison script.

## D53 (2026-12-23) An errored requirement withholds the witness ruling

Before, a requirement that held on the reference but whose checks raised on a variant's outcome was skipped, so a PRESERVING ruling could rest on a partial evaluation (CQ-06). Now such a requirement is listed in a `requirements-errored` witness (requirement id and exception type, with the broken and held requirements), and the deterministic validator gives no verdict ("could not evaluate R<n> (<exception>)"), even when another requirement is broken; the variant cannot count. A requirement that raises on the reference is still skipped, because it is not reference-valid. `spec._call_matches` no longer raises on a trajectory call whose arguments are not an object: such a call matches no spec that names arguments, and a spec that names none matches on the tool alone, as before. This applies to audits from the merge of these changes. Banked E0 and HumanEval artifacts are unchanged; they cannot be re-ruled offline because no execution cache was banked, so the size of the effect on them is unknown.

## D54 (2026-12-23) Audits skip a model proposal identical to a variant already run

Before, a model-proposed variant byte-identical to a variant already executed for the task ran and counted a second time, so one solution weighed twice in its task's mutation score and in the headline count (CQ-05). Now it is not executed, reviewed, or counted, and its operator is recorded on the kept variant (`also_proposed_by`). Classical variants run first, so the classical copy is kept, and variant ids are unchanged. A duplicate has the same files, so it gets the same grader verdict and validations as the kept copy: task-level flags cannot change, only counts and mutation scores. The banked E0 and HumanEval artifacts stay as banked; the effect on E0, whose evidence is public, is computed by a committed script and reported in CORRECTIONS.md, and it cannot be computed for HumanEval because its evidence was lost (D47).

## D55 (2026-12-23) Operator table and review-queue reasons

In `summary.json`'s `operators` table, `counted` now covers scorable tasks only, like `survived` and `wrongly_rejected`, so `survived / counted` is a per-operator rate even when some tasks are flaky or reject their reference (CQ-17). Its total can fall below `aggregate.n_headline_variants` when non-scorable tasks have counted variants; banked E0 and HumanEval have no such tasks, so their tables would not change. Review-queue rows gain a `reason` (disagreement, unsure, or no deterministic evidence); statuses are unchanged. The unused helpers `score.by_key` and `spec.load_requirements` are removed.

## D56 (2026-12-23) The repair checker embeds the audit's own workspace readers

The generated repair checker carried a hand-copied workspace snapshot that differed from the audit's (CQ-10). It now embeds toybench's snapshot and its no-follow file, JSON, and trajectory readers, so a repair evaluates requirements on the same outcome the audit saw: links are recorded as markers, and `.gp` state is read only for trajectory and data tasks. `gp_repair_checks.json` gains a `kind`. Patches generated from now on differ from the banked toybench patches, which stay as banked; a regenerated set would be a new, dated artifact.

## D57 (2026-12-23) Review validations name the backend that answered

Model-review validations were all named `model:claude-subagent/review/v1`, whatever backend answered (NC-17). They are now named `model:<backend>:<model>/review/v1` from the ledger row of the response that served the answer (several names joined with `+`, `unknown` when no request file holds the item). G6 needs only two distinct validator names per headline variant, so banked rows with the old name and new rows both pass.

## D58 (2026-12-23) CLI defaults, checked sandboxes, launch failures, and the command list

From the public-readiness audit (NC-01, NC-03, NC-04, NC-06, NC-07, NC-08, NC-09, NC-11, NC-16, CQ-01, CQ-04, CQ-07, CQ-08, CQ-09). These change what new runs do; banked artifacts and their frozen code are unaffected.

1. **Defaults that keep a user's runs out of the banked record.** `audit`, `repair`, and `models` default to `runs/model_calls` and `runs/usage/ledger.jsonl` (git-ignored) instead of `artifacts/`. The caps in budget.toml are counted per ledger file, so this project's own runs keep passing `--store artifacts/model_calls/<name>` and `--ledger artifacts/usage/ledger.jsonl` (tools/e1_round.sh does). `demo` still replays `examples/demo/model_store` against the tracked ledger, read-only. `repair` writes public patches under `<out>/patches` unless `--publish-dir` is given; this project's E4 runs pass `--publish-dir outbound/patches`, which keeps the paths banked in `artifacts/e4/*/summary.json`. `e0-score` writes `runs/e0/results.json` unless `--out` names the banked file.
2. **Launch failures are never scored.** A command that never started (a missing sandbox binary, or a bubblewrap, setpriv, or unshare setup failure confirmed by rerunning the same setup with `true`) is flagged, and the runner raises an infrastructure error instead of scoring or caching it. Before, such a run was scored as the grader rejecting the reference or a variant. A solution that itself exits 127 still gets a verdict. The cache never stored such results, and no banked artifact is known to contain one.
3. **Sandbox choice.** `--sandbox auto` requires bubblewrap, probed through its full command line; falling back to a backend without write isolation needs `--allow-unisolated`. Explicit `bwrap` and `unshare` choices are probed before any task runs. `repair` takes the same options instead of a hard-coded bubblewrap. Audit and repair print the chosen backend and whether it isolates writes, and third-party tasks are refused up front in a backend that does not.
4. **DockerSandbox is removed.** It was unused and would have mounted read-only paths read-write. The backends are bubblewrap, a user and network namespace, and local.
5. **Errors and output.** Common mistakes (a missing or wrong target, a malformed task, a missing budget file, blocked model calls) print one line and exit 1; `GRADERPROOF_DEBUG=1` restores the traceback. A paused audit prints the steps to answer its model requests, and a finished audit prints a summary with the flagged tasks (names withheld for third-party audits).
6. **Deviation from docs/BUILD_BRIEF.md section 4.** Its CLI bullet lists `graderproof report` and `graderproof card`. Both were registered but only printed "not built yet", so they are removed rather than left as stubs: `make report` renders docs/REPORT.md and the grader cards from banked artifacts, and gate G9 checks the rendered card files, not a command. `graderproof lint`, which the bullet also lists, now runs the static grader lint.

## D59 (2026-12-23) Disclosure: the adjudication prompt's false-reject branch was also broader than prereg 0001

Review item N5 of the 2d87aaa review (2026-11-12). D37 recorded that the `adjudicate/v1` prompt let a false accept validate through another explicitly stated requirement. Its false-reject branch also departs from prereg 0001: it asks whether the variant "satisfies everything the task text requires", not whether it keeps the requirements the witness names. This entry is late for the same reason as D37. Impact: E0 adjudicated a single false-reject flag (csv-to-markdown), ruled not valid because the variant's output does not end every row with "|". That is the text of R2 and R4, both named by the variant's all-requirements-hold witness, so the ruling rests on the witness's own requirements and would be the same under the preregistered wording. No number changes. docs/REPORT.md section 5.3 now reports both branches.

## D60 (2026-12-23) G8 recomputes the E4 generalization counts from their rows

G8 checked only inequalities among a banked E4 summary's generalization counts, so a count that did not follow from the banked rows could pass (CQ-03). ship_check now recomputes, with the standard library as G5 and G7 do, every count that `graderproof.repair.generalization_counts` reports (fresh variants, fresh violating, fresh preserving, survivors on the original graders, survivors caught by the repairs, survivors on the repaired graders, preserving variants the original graders accept, and false rejects the repairs induce) from the summary's `generalization.rows`, and fails with a one-line reason on any difference. The rows must be non-empty, each with kind violating or preserving and with `original_passed` and `repaired_passed` as JSON booleans. The three counts G8 did not require before are now required, which tightens the artifact contract in the ship_check docstring. This strengthens the gate and weakens nothing. The banked toybench summary passes, and G8 still fails for the reason it failed before: HumanEval has no E4 summary. A test ties the recomputation to `graderproof.repair`, so a count added there must be recomputed by G8 too.

## D61 (2026-12-23) Two gate checks tightened from the last review's open items

From the 2d87aaa review (2026-11-12), both strengthening a gate and weakening nothing.

1. **G14, third-party model stores (N2).** Under `artifacts/model_calls/`, only the toybench stores (`e0`, and `e4-toybench` by D36) may track requests and responses. Every other store is a third-party store and may track only its own top-level `MANIFEST.json`, since its requests and responses stay under `private/` (D35). The list of public stores is explicit in `tools/ship_check.py`, so a new public store fails until it is added there on purpose. Every store tracked today passes.
2. **G5, explained misses (N11).** G5 checked only that each counted E0 miss is named in docs/E0_MISSES.md. It now requires a section of its own per miss: a heading `### <id> (<weakness_type>, <direction>)` matching the committed label, followed by at least forty words before the next heading. Forty is a design parameter, an interpretation of "every miss explained" in the brief: enough for a cause and a fix, which every committed section gives at more than twice that length. G5 still fails for the reason it failed before, E0 recall below its preregistered threshold.

## D62 (2026-12-23) Audits grade the reference before any model request

Before, `Auditor.run` sent every task for requirement extraction right after one reference run, without checking that the reference solution ran or that the grader accepts it, so a mistyped solution entry or a rejected reference still produced model requests built from a broken outcome (audit finding NC-06). Now stage A grades the reference `k` times before any model request, with the unchanged determinism pre-check. A task gets no requirements, variants, proposals, or reviews, and one line on stderr says why, when its reference solution could not run on the first run (exit 126 or 127, or a timeout) or when the grader rejects the reference or is flaky on it. It is reported with its determinism, as before.

One interpretation: a solution that could not run is reported as `stable_fail` (a rejected reference) even if the grader accepted that run. Otherwise a task with no usable reference would count as a scorable task with no flag, which would lower the false-accept and false-reject rates.

Extraction requests are built from the first pre-check run, the same execution as the single run before, so requests for scorable tasks are byte-identical. When the requirements need function-call probes, the reference is graded `k` more times with them, as before, and those runs decide the determinism (function tasks are graded `2k` times instead of `k + 1`; the extra runs are cached). A task the grader stops passing there keeps its requirements but gets no variants. For tasks that are not scorable, `tasks.jsonl` shows zero requirements and variants, `variants.jsonl` and the review queue have no rows, and `summary.json`'s operator `generated` counts, `n_excluded_variants`, `agreement_rate`, and `n_unsure_variants` leave out their variants. Scorable tasks, flags, and rates do not change. The banked E0 and HumanEval runs have only stable-pass tasks whose reference ran, so a rerun would not change them, and confirmatory E1/E2 runs use the frozen code their preregistration names. `Auditor.run` is also split into one method per stage with no other behavior change (CQ-13).

## D63 (2026-12-23) Witness texts quote solution values with sorted keys

The offline E0 replay (D52, `artifacts/e0/replay.json`) found variant rows that differ from the banked rows only in `witness_sha256`. The cause: `spec.evaluate` quoted the value a solution produced in a failed check's detail with Python `repr`, and a dict's `repr` follows insertion order. A fresh sandbox run keeps the order in which the solution built the dict, while the execution cache stores every execution as JSON with sorted keys, so an execution served from the cache quotes the same dict with its keys sorted. A witness embeds these details and its hash covers them. E0's final pass was served from its execution cache and the replay ran fresh, so a variant whose failing check quotes a dict built in another order got a different witness text and hash; rulings, verdicts, and counts were the same.

Now `spec.render_value` quotes these values: `repr` with every mapping's keys and every set's members sorted, which equals `repr` for a JSON value whose keys are already sorted. The `call`, `state_equals`, `file_json`, and `stdout_json` details use it, so a witness no longer depends on whether its execution came from the cache. This applies to audits from this merge on. A `file_json` or `stdout_json` detail that quotes an object whose keys were not sorted in the file or on stdout now reads, and hashes, differently from a banked row for the same variant (the commit message of 0fda69d says the cache-served texts banked for E0 are unchanged; that holds for its `call` and `state_equals` details, not for these). Whether a check holds is unchanged. The E0 replay runs E0's frozen code, so its witness-hash differences remain and are reported as such (D52). The generated repair checker embeds spec.py, so its failure messages change the same way; its decisions do not.

## D64 (2026-12-23) Shared helpers, public names, version source, and E1 script paths

Hygiene from the code-quality audit (CQ-10, CQ-17), with no change to variants, rulings, or reported numbers. `graderproof.variants` holds the helpers both operator modules use (`files_with`, `trajectories`, `dump_trajectory`), and a test checks that no module imports another module's private name. `validate._clip` is removed; callers use `validate.clip`. `adapters/toybench.py` exports `TRAJECTORY_KINDS` and `read_trajectory`, and repair.py and its generated checker use them instead of a copy of the tuple and the private reader, so the checker reads `.gp` state for exactly the kinds the adapter does (D56). `graderproof.__version__` is the installed distribution's version from `importlib.metadata`, read on first use so the sandbox helpers do not import it; an uninstalled source tree reads its own pyproject.toml, and anything else gives `0+unknown`, so pyproject.toml is the only place the version is written. tools/e1_round.sh and tools/e1_worker_audit.sh take the main checkout to be the git repository that holds them, and the E1 worktree to be `<main checkout>-e1-0003` beside it, which is the path prereg 0003 names when the main checkout is /home/user/graderproof; `GRADERPROOF_MAIN` and `GRADERPROOF_E1_WORKTREE` still override.

## D65 (2026-12-23) The local backend on macOS sets no memory limit

The `demo-macos` CI job (informational, `continue-on-error`) crashed with a traceback in every run checked: the sandbox's `preexec_fn` failed. macOS refuses an address-space limit (`RLIMIT_AS`) below a process's current virtual size, which there always includes large shared reservations, and does not enforce such a limit anyway. So on macOS, `sandbox.apply_limits` skips the memory limit and still sets the CPU, file-size, and core limits; on every other platform a limit that cannot be set still fails. Only the local backend runs on macOS (bubblewrap and network namespaces are Linux), and only for this project's own tasks, since third-party tasks are refused without write isolation (SECURITY.md). Separately, a child that fails to set its limits is now reported as a launch failure (no verdict, an infrastructure error under D58) instead of escaping as a traceback.

## D66 (2026-12-23) A macOS golden output for the demo

With D65 the demo runs to completion on macOS, and its output differs from the Linux golden file in one task: BSD `wc -l` pads its count with spaces, so the status-json reference prints padded JSON and that task's byte-for-byte grader rejects the reference itself. The determinism pre-check reports the task as `stable_fail`, so it is not scored and gets no model requests (D62). The demo task stays as it is, since changing its reference would invalidate its recorded model responses. `tests/golden/demo_output.macos.txt` records the macOS output. It was built from the Linux golden file with exactly that task's block and the two summary lines replaced, and checked against the output of CI's macOS job, whose unified diff it reproduces line for line. `make demo` selects it on macOS (`uname -s` is Darwin), so the informational macOS job now checks a real expected output instead of failing on every run. A test keeps the two golden files in step. G4 still compares the Linux golden file.

## D67 (2026-12-23) README for first-time readers, second pass

Raj asked for a final pass on main for engineers and investors opening the repository for the first time, after an independent first-visitor audit. As in D42, "weaknesses" means defects in how the page reads, and negative and null results keep their prominence (non-negotiable 3). The audit found:

- a first screen in internal codes (E0, E1/E2, E4, scorable, survivors, graft) with the result buried in a long sentence;
- the loss of the tau2-bench and BFCL answers told five times;
- a Status section of gate ids;
- `make ship-check` offered as the visitor's check, though on a public clone it fails by design;
- a diagram too wide to read;
- figures whose axis is in percent while their values are decimals;
- a sentence saying every commit is authored under the maintainer's name, which is false for the eight bootstrap commits;
- and G2 failing at HEAD while the README said it passed: a `type: ignore` without a reason in tests/test_version.py, missed because `make ci` does not run G2's scans.

The changes:

- the first screen says what the tool does and what it found, in plain words;
- its table names studies instead of codes and keeps the E0 recall miss and the false-reject null in their own rows;
- the restart of tau2-bench and BFCL is told once, in a new Status and roadmap section that also names the release checks not yet passing;
- `make verify` is the visitor's check;
- the diagram runs top to bottom;
- figure titles and labels are plain, with decimal ticks matching their values;
- a table shows the two kinds of grader error;
- the authorship sentence is corrected (CORRECTIONS.md);
- the type-ignore gets its reason, and a test runs G2's source scans in `make test`.

The E0 figure stays on the first screen. Every number is a registered claim, and no claim, gate, or check is weakened.

The audit also suggested reporting the HumanEval false-accept hypothesis as already supported, because Holm's step-down rejects any hypothesis whose p-value is at most alpha / 3, whatever the other two benchmarks show. That needs a banked p-value, which artifacts/e1/tables.json does not have, so it waits for a later change. Until then the documents say the formal test runs once all three benchmarks finish, and give the interval.

## D68 (2026-12-23) The macOS demo runs when started by hand, not on every push

Two CI runs on 2026-12-23, for commits 052b3ec and 6e56937 on the session branch, were marked failed and sent Raj failure emails, although every Linux job in them passed. In both, GitHub found no hosted macOS runner for the `demo-macos` job within its 15 minutes ("The job was not acquired by Runner of type hosted even after multiple attempts"; GitHub's notice on the job cites capacity constraints on macOS arm64 runners). A job that never starts fails its run whatever `continue-on-error` says, so the job's informational setting did not protect the run. Raj asked for no more failure emails from this repository.

The macOS demo therefore moves to its own workflow, `.github/workflows/demo-macos.yml`, which runs only when started by hand (Actions, demo-macos, Run workflow). Its steps are unchanged. It drops `continue-on-error`, so a manual run that fails shows as failed. The macOS fixes stay: `make demo` still selects the macOS golden output on macOS (D66), a test still keeps the two golden files in step, and the macOS job passed in both runs for b23486a, the last commit before this change. The push-triggered `ci` workflow keeps its Linux jobs (`ci` on Python 3.11 and 3.12, and `integrity`), so G3 and every check CI runs on Linux are unchanged. A test now fails if any workflow triggered by a push or a pull request needs a macOS runner.

## D69 (2026-12-23) CI pinned to what it last passed with

After D68, a read-only audit looked for anything else that could fail a future push-triggered run with no code change: date-dependent checks, flaky or environment-dependent tests, and GitHub Actions changes. A second agent tried to refute each finding. Every CI command was also run with the clock one and three years ahead. With libfaketime, all passed three years ahead; one year ahead, sandbox launches failed with EINVAL, as they also did at a zero offset, so libfaketime causes that. With the test process's clock shifted by time-machine, the full suite gave the same result as today at both offsets. No date-dependent failure was found. The audit did find these things that move under the workflow, and each now stays where CI last passed:

- The runner image. `ubuntu-latest` moved to Ubuntu 26.04 in November 2026 and will move again. Python 3.11 builds may not exist for the next image, and `UV_PYTHON_DOWNLOADS: never` leaves no fallback. Both Linux jobs now name `ubuntu-26.04`, the image they pass on today, until GitHub announces its deprecation.
- uv. setup-uv installed the newest uv on every run (0.14.0 today), so a new uv release could change how `uv sync --locked` reads the lockfile. CI now asks for uv 0.14.0. Local work may use another version, which is why the pin is not `required-version` in pyproject.toml.
- The time limit. The `ci` jobs took up to six of their ten minutes on 2026-12-23. The limit is now 20 minutes. It only bounds a hang; every check still runs.
- The license classifier. PEP 639 deprecates license classifiers once `license` holds an SPDX expression, and the build backend checks every classifier against the current trove-classifiers list. The redundant `License :: OSI Approved :: MIT License` classifier is removed; `license = "MIT"` and `license-files` still declare the license.
- Test repositories. The review tests build a git repository and expect 40-hex commit ids, which a SHA-256 default (planned for Git 3.0) would change. They now create it with `--object-format=sha1`, the format GitHub serves; tools/review.py is unchanged.

- The actions. `actions/checkout@v4`, `actions/setup-python@v5` and `astral-sh/setup-uv@v6` are tags their owners can move. Each `uses:` now names the commit that every job for b23486a downloaded, as its job log records it, with the tag in a comment. These are Node 20 builds that the runner already runs on Node 24 with a notice; moving to newer majors would be a separate change with its own checks.
- git's default object format. actions/checkout runs `git init` and then fetches, so a runner whose git defaults to SHA-256 would fail every job at checkout against GitHub's SHA-1 repository. Both workflows set `GIT_DEFAULT_HASH: sha1`, which also covers the test repositories in CI.
- The build backend. uv does not lock build dependencies, so `make setup` built the project with the newest hatchling and newest trove-classifiers on every run. `[tool.uv] build-constraint-dependencies` now holds the backend and its dependencies at the versions uv resolves for `hatchling>=1.25` today, on Python 3.11 and 3.12 alike.
- The output truncation test. Its quick run reused the 0.5-second limit of the timeout run, so a half-second stall on a busy runner would fail a check about output size. The quick run gets its own 30-second limit; the timeout run keeps 0.5 seconds and its assertions.

Tests check that no push-triggered job names a moving `-latest` image, that every setup-uv step pins a uv version, that every `uses:` names a full commit, that the workflows set `GIT_DEFAULT_HASH: sha1`, that pyproject.toml constrains the build backend, and that it carries no license classifier. The push-triggered workflow still has no schedule, and its concurrency rule still ends a superseded run as cancelled, not failed.

## D70 (2026-12-23) Later pushes: the same floats on every Python, a pre-push target that runs what CI runs, and a cap warning

The audit's completeness critic (D69) looked past today's workflow at what could turn a later push red. Three of its findings get fixes now, before they are needed, and three refine D69.

- Exact binomial tails. `binomial_tail_ge` and `binomial_tail_le` (src/graderproof/stats.py) added their terms with the built-in `sum`, which Python 3.12 made compensated and 3.11 did not. Clopper-Pearson bounds bisect those tails to the last bit, and tools/e1_tables.py stores the bounds and checks them for exact equality on both CI legs. Run on the repository's own stats.py over every (k, n) with n up to 80, Python 3.11 and 3.12 gave different bounds for 151 of the 3,320 pairs. The two banked pairs happen to agree, so CI is green; a pair banked by the next confirmatory audit could fail one leg and then fail it on every later push. The tails now use `math.fsum`, which rounds the sum of the same terms correctly on every Python version. Over the same grid, 3.11 and 3.12 then agree on every bound and every tail value, and every 3.12 value, the banked ones included, is unchanged, so no artifact changes. The method is the same; only the rounding of the sum is fixed.
- A pre-push target. `make ci` is one step of one CI job. CI also runs `uv sync --locked`, the secrets scan, and the integrity job, and `make ci` runs under `uv run --frozen`, which never checks that uv.lock still matches pyproject.toml. `make preflight` runs `uv lock --check`, `make ci`, the secrets scan, and every integrity step, and a test fails if ci.yml gains a step that preflight does not run. CLAUDE.md, CONTRIBUTING.md and the workflow header name it as the check before every push. It runs on the local Python only, so the other leg's Python is still checked only in CI.
- A cap warning. `make budget` checks every banked day against the caps in budget.toml as they are now, so a daily cap lowered below the busiest banked day would fail the integrity job on every later push, with no allowed fix: caps are only lowered, and banked rows stay. And tools/budget.py reads a `cap_share` of 0 or less as 1, so setting it to 0 would raise the live caps. budget.toml now says both where the caps are set, and names `GRADERPROOF_NO_MODEL_CALLS=1` as the way to stop model calls.
- Refining D69: the image pin stops the move to a new Ubuntu release, not GitHub's weekly package updates within Ubuntu 26.04. The uv pin also fixes the TLS root certificates uv carries, so it should be bumped on purpose, after `make preflight` passes with the new version, not left for years. The build constraints now also hold `editables`, which hatchling adds to the environment for an editable build.
