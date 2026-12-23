# Iteration log

History moved out of STATUS.md, newest first. Written by the build agents as they worked, so it records the constraints of the build environment along with the results.

## 2026-12-23, goal_turn 11: no more CI failure emails

- Raj reported failure emails from this repository and asked for no more, then the wrap-up. Both came from runs for 052b3ec and 6e56937 on the session branch. Every Linux job in them passed, but GitHub found no hosted macOS runner for the informational `demo-macos` job within its 15 minutes, and a job that never starts fails its run whatever `continue-on-error` says. The macOS demo now has its own workflow, started by hand (D68), and a test fails if any push-triggered workflow needs a macOS runner.
- A read-only audit workflow looked for anything else that could fail a future push with no code change: date-dependent checks, flaky or environment-dependent tests, and GitHub Actions changes, with a second agent trying to refute each finding. Every CI command was also run with the clock one and three years ahead. Under libfaketime everything passed three years ahead; one year ahead, sandbox launches failed with EINVAL, as they also did at a zero offset, so libfaketime causes that. Shifting only the test process's clock with time-machine gave the same suite result as today at both offsets. No date-dependent check was found.
- What moves under the workflow is now pinned to what CI last passed with (D69): the runner image (`ubuntu-26.04`), uv (0.14.0), the three actions (the commits their tags gave every job for b23486a), git's default object format (`GIT_DEFAULT_HASH: sha1`), and the build backend (`[tool.uv] build-constraint-dependencies`, recorded in uv.lock). The `ci` job may take 20 minutes instead of 10, the license classifier that PEP 639 deprecates is gone, the review tests create SHA-1 repositories explicitly, and the output truncation test's quick run has its own time limit. Tests check each of these.
- Before the push, both CI jobs ran from fresh clones with uv 0.14.0, the system Pythons, and empty caches, as on a cold runner: `make ci` on 3.11 and 3.12, the secrets scan, and every integrity check passed.
- The audit's completeness critic looked at later pushes and found three more traps, fixed under D70. The exact binomial tails summed with the built-in `sum`, which Python 3.12 compensates and 3.11 does not, so the two CI legs disagreed on 151 of 3,320 Clopper-Pearson bounds (n up to 80) that `e1_tables --check` compares exactly; with `math.fsum` they agree everywhere and no banked value changes. `make preflight` now runs every CI step locally, and budget.toml warns that a cap below a banked day fails `make budget` for good. The 3.11 leg, the 3.12 leg, and the integrity job were simulated again before the push.
- Housekeeping: six merged worktrees and their local branches, left by goal_turn 10's agents, were removed. The remote has only main and the session branch.
- No single calls through the client wrapper and no review run.

## 2026-12-23, goal_turn 10: improvement loop, merges to main, public cleanup

- Raj asked for a self-paced loop of audits and fixes with as many agents as needed, commits under Raj's name (each with a Co-Authored-By trailer for Claude), and a final cleanup of main for public viewing; at the end, to merge to main, audit main as a first-time visitor would see it, and fix what that finds.
- Two waves of implementer agents worked in separate worktrees; each branch was merged after `make ci`, with its behavior changes recorded in DECISIONS.md first. CLI: safe defaults under `runs/`, probed sandboxes, launch failures raised and never scored, one-line errors, and `graderproof lint` (D58). Audit: the reference is graded before any model request (D62), and `Auditor.run` has one method per stage. Witness texts no longer depend on the execution cache (D63), which explains the replay's witness-hash differences. Hygiene: shared helpers, public names, the version source, and the E1 script paths (D64).
- Gates: G8 recomputes the E4 generalization counts from their rows (D60). G14 fails on tracked third-party model calls, and G5 needs an explained section per counted miss (D61). D59 records the second branch of the adjudication prompt's deviation from prereg 0001.
- E0: a duplicate check (`artifacts/e0/duplicates.json`) found solutions counted twice; CORRECTIONS.md reports the effect, which changes no flag. The offline replay of the frozen E0 audit is banked (`artifacts/e0/replay.json`) and reported.
- Demo: the output names each broken requirement with its text, the witness, and a model variant's change, says how many flagged variants were cut, and ends with a legend. The audit pipeline is importable from the package root, and the README's library snippet is run by a test.
- macOS: the demo crashed there in every CI run, on the memory limit (fixed, D65). A macOS golden output records the one task whose strict grader rejects BSD `wc` output (D66). All CI jobs are green on main, macOS included, for the first time.
- Figures: bars in one validated blue that reads on GitHub's light and dark themes, plain titles and labels, and decimal ticks that match the printed values.
- First-visitor audit (a read-only subagent) of main: the README was restructured for first-time readers (D67), with the E0 recall miss and the false-reject null kept on the first screen; docs/REPORT.md lost its internal notes and gained the HumanEval figure; the false authorship sentence and the G2 regression (a `type: ignore` without a reason, which `make ci` did not check) were corrected (CORRECTIONS.md), and `make test` now runs G2's source scans.
- main was fast-forwarded to the session branch (no force-push). No single calls through the client wrapper and no review run on this day, so G12 still reads the 2026-11-12 review as stale.

## 2026-12-23, goal_turn 9: improvement loop, sandbox hardening

- Raj asked for a self-paced improvement loop with as many agents as needed, commits under Raj's name (each with a Co-Authored-By trailer for Claude), and a final cleanup of main for public viewing.
- SEC-3 is done (D48). The bubblewrap child drops to an unprivileged user on a root host, and more of the host is hidden. Probing the first version showed that bubblewrap creates mount-point parents with their source's 0700 mode, so they are now created explicitly with 0755 inside the tmpfs.

## 2026-11-25, goal_turn 8: fresh container, recovery, front-page upgrade

- README.md: a HumanEval figure now opens the first screen, beside the E0 figure. A CI badge was added. The Status section is three short bullets: what passes, what comes next, and the preregistered negative result. It drops a stale review date and hides nothing. Main was fast-forwarded with Raj's approval.
- The session resumed in a fresh clone at e6d5770: `private/`, `runs/`, the E1/E2 worktree, and the D44 key were gone (D47). bubblewrap 0.9.0 was reinstalled, the version the banked artifacts record.
- HumanEval: the private original rows were restored from git history (SHA-256 matches `PUBLIC_ROWS.json`), and the public rows were republished under a new key; G14's checks pass and the flags recompute unchanged.
- tau2-bench and BFCL: paused; they restart under a dated amendment with fresh stores (D47). The E1 round scripts, which lived only in `runs/`, are committed under `tools/`.
- README.md: "Why this matters", "Roadmap" (plans, not results), and "Repository map"; the paused audits are stated plainly in README.md and docs/REPORT.md (CORRECTIONS.md).

## 2026-11-12, goal_turn 7: release sprint, keyed public rows, preregistered E1 summaries

- BFCL E1/E2: 11 requests (6 proposals, 5 reviews) answered by model-worker subagents. All 11 transcripts passed the D24 audit and all 11 responses validated; they were ingested from the 0003 worktree. The audit round then paused with 19 review requests pending. 2026-11-12 is at the cap of 60 single calls.
- The release sprint (Raj's message, repeated) ended NOT-READY at 50e6de6: the public HumanEval variant ids were reproducible content hashes (D43). D44 republished the rows with keyed ids, D45 updated main for the fix, and D46 reports the preregistered summaries. The entries below record the details.

## 2026-11-12, goal_turn 6 (continued past midnight UTC)

- The open findings of the 5677b9f review were fixed by a workflow of implementers and adversarial verifiers (c647941): G5 drops reference-level flags and ties each adjudicated variant to its task, its flag, and the ledger's response hash; G14 fails on tracked third-party evidence; the 0.90 allowlist row is narrowed and every threshold comparison is tested against the artifact; adjudication provenance records the tool's own commit.
- The G12 review of the current HEAD runs on 2026-11-12, the first UTC day with an unused review run.
- The review of 2d87aaa returned BLOCK: the E4 mutation score before and after repair was not reported (B1), and G7 accepted audits citing any preregistration (B2). Both are addressed; its non-blocking issues are logged.
- E1/E2: 47 answers by audited model workers were ingested within the cap. HumanEval finished all four rounds and is the first complete confirmatory audit of a public benchmark; BFCL and tau2-bench continue.
- The first GitHub Actions run on main failed 7 tests that pass locally; D41 fixed the runner's interpreter location and the upstream HumanEval driver's start method without skipping a test (5373797, green on main). Fast check on 5373797: 9/14. RELEASE-READY 5373797.
- Release sprint (Raj's message, repeated on 2026-11-12): experiments paused; secrets scan clean; nothing under `private/` or `runs/` tracked now or in history; author and committer identities are Raj's GitHub noreply address, the Anthropic noreply address, and GitHub's; every email address in tracked files and history is a fictitious or benchmark placeholder. A four-lens audit workflow found that the public HumanEval task hashes reverse to task ids (by design, for G7) and that classical variant ids can be matched by regenerating the variants, which exposes the classical survivors (D43). The documents now say so; the sprint ended NOT-READY.
- D44: `tools/publish_rows.py` republished the HumanEval rows with keyed ids and no operator names, and G14 now checks every third-party audit for keyed rows (fresh clone) and for rows that republish from their private original (original checkout). The regeneration attack matches none of the public rows.
- SECURITY.md and the HumanEval and tau2-bench adapter notes now match the keyed-rows policy (audit finding PD6). Fast check on b9b3a8d: 9/14. Main updated for the disclosure fix (D45).
- README lens fixes (D46): `tools/e1_tables.py` banks the preregistered median and IQR of HumanEval's per-task mutation score and exact intervals for the E1 and E2 rates, and a test checks the bank against a recomputation. README.md and docs/REPORT.md section 5.6 report them; the E2 null shows its interval and base, the E4 caveat sits beside its numbers, the review-process claim is accurate, and related work is corrected (CORRECTIONS.md).
- Release audit, open non-blocking items (verified by its adversarial verifiers):
  - SEC-1, SEC-2: `make secrets-scan` misses some credential shapes and does not scan commit messages, history file names, binary blobs, or files named by `*_TOKEN_FILE` variables.
  - SEC-3: the bwrap child runs as root and can read root-only files outside `$HOME`; this is the next action.
  - PD3: two web-UI commits carry a non-UTC offset.
  - PD4: D15 and D21 mention plan sharing and Actions minutes.
  - PD5: no personal-data rule in the scanner.
  - README F4: D37 covers only the false-accept branch of the adjudication prompt; this is review item N5.
  - README F9: the Status gate list is template text rather than rendered from a banked fast check.
  - Refuted: PD1, PD2, and third-party F7.
- Final README pass for first-time readers (D42): current gate state in the Status section, the HumanEval headline with its mean mutation score and validator agreement, a plain description of what a finding looks like on the synthetic demo, and one repeated limitation merged.

## 2026-11-11, goal_turn 6: E1 round 1 answered, text clipping found, release sprint

- Final fast check of goal_turn 5 on 4f53770: 9/14 (G5, G7, G8, G9, G12 fail).
- E1/E2 round 1: model-worker subagents answered the 17 requirement-extraction requests; all 17 transcripts passed the D24 audit. Workers reported cut task texts: the frozen code clips text bound for model requests, which hid every tau2-bench customer request. `tools/clip_audit.py` measured the cuts per store (none in HumanEval, E0, E4, or the demo). Nothing was ingested; D38 records the decision to amend prereg 0002 before any E1/E2 data. The amendment workflow was stopped in its read-only scope phase when the release sprint arrived.
- Release sprint: publication checks passed; README.md gained a pitch paragraph and a Status section; STATUS.md updated.
- Release sprint finished: RELEASE-READY e4daee8; Raj merged it into main and made the repository public.
- prereg 0003: the code change was scoped, implemented, and checked by an adversarial workflow (27d9349), then the amendment was frozen (22b8832). The E1/E2 worktree `/home/user/graderproof-e1-0003` holds new stores; round 1 rebuilt 24 extraction requests with no cut field.
- A session heartbeat (every 30 minutes) carries Raj's standing order.

## 2026-11-11, goal_turn 5: E0 complete, E4 on toybench, README and report

- E0 (prereg 0001) finished from the frozen worktree at 1629c30: the remaining review batches were answered by model-worker subagents and their transcripts audited, flags that were not detections were adjudicated (D34), and the preregistered scoring command was run; the labels were committed unchanged and match the hash committed in 7fab903 (a34b46a). H1 (recall at least 0.90) is not met and H2 (precision at least 0.90) is met; docs/E0_MISSES.md explains every miss (e43683f).
- E4 ran on toybench from the frozen E1 worktree, reusing E0's banked requirement answers (D36): repairs for every grader with a surviving variant and a generalization batch on fresh variants (da44920).
- README.md, docs/REPORT.md, the toybench grader card, and two figures are rendered from artifacts by `make report`; claimcheck, freshness, and citecheck pass (e43683f, c07ee5e). docs/REVIEW_LOG.md lists the non-blocking issues of the df55c18 review and what became of each.
- G1's evidence line now counts passed tests rather than all collected tests (5677b9f).
- Independent review run on 5677b9f (artifacts/review/).
- Model calls today: 36 single calls through the client wrapper, within the daily cap.

## 2026-11-04, goal_turns 3 and 4: review fixes, adapters, claim tooling, E0 and E1 under way

- Milestone review before the E0 freeze (763b03d): REVIEW: BLOCK with five blocking issues. Package fixes in 2d8058f (D24 to D28) and gate fixes in 51fe7b3 (D33), with the falsification scenarios ported as tests.
- E0 materials: 72 toybench tasks from an independent planting subagent and the SHA-256 of their labels (7fab903); prereg 0001 frozen (1629c30); the E0 audit started from a frozen worktree.
- Adapters merged for HumanEval (D29), BFCL V4 (D31), and tau2-bench v1.0.1 (D32); claim tooling merged (claimcheck, freshness, citecheck, report; D30).
- prereg 0002 frozen for E1 and E2 with its sample (f63b2d9); third-party model stores made private with hash manifests (D35); E3 and E6 runners built (cec7cbd).

## 2026-10-23, goal_turns 1 and 2: launch settings, M1, benchmark decisions

- Launch settings recorded (ALLOW_PUSH, CAP_SHARE 0.2), bubblewrap as the sandbox, and Claude Code subagents as the model backend (1ef9c3e).
- M1: the offline audit pipeline, the toybench adapter, and the offline demo with its golden output (85f4f22).
- Benchmark decisions D18 and D19 and survey notes (0e19aa8); model-proposed variants, item-level response reuse, and the preregistration chain (8bba7eb).

## 2026-10-23, goal_turn 0: bootstrap

Bootstrap from docs/BUILD_BRIEF.md section 10.1: brief copied and hashed, `make doctor` run, CLAUDE.md, heartbeat prompt, reviewer and citation-checker subagents, package scaffold with core data model, all make targets (unbuilt ones fail through tools/stub.py), tools/ship_check.py for G1 to G14, docs/PLAN.md.
