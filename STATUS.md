goal_turn: 11
STATE: ACTIVE

# graderproof status

This is the build agents' working state, written as they worked (see CLAUDE.md); the README's Status and roadmap section is the public summary. "Needs Raj" lists actions only the repository owner can take.

Updated 2026-12-23. History lives in docs/LOG.md.

## Gates (from `python tools/ship_check.py --fast`; only a full run counts)

Fast check on 92f5698 (2026-12-23, the last code commit of this session): **9/14**. G5, G7, G8, G9, and G12 fail. GitHub Actions CI runs on every push on Linux, with everything that moves under it pinned (D69); the macOS demo runs when started by hand (D68).

| Gate | State | Evidence or blocker |
|---|---|---|
| G1 Build and tests | PASS | 984 tests pass (8 skipped); core line coverage 99.3% over 30 files |
| G2 Static quality | PASS | ruff, ruff format, mypy --strict clean; every ignore has a reason. It failed from e0992d9 to 7a1bec4 on a type-ignore without a reason, which `make ci` did not check; `make test` now runs G2's source scans (CORRECTIONS.md) |
| G3 CI parity | PASS | ci.yml runs `make ci` on 3.11 and 3.12; parts pass |
| G4 Offline demo | PASS | under `unshare -rn`, no ledger change, matches the golden output |
| G5 Tool validity | FAIL | preregistered negative result: E0 recall is below the 0.90 threshold (H1 not met); precision met it (H2). Only a new planted set under a new preregistration can retest it. Every counted miss has an explained section (checked since D61) |
| G6 Validation integrity | PASS | every headline variant of E0 and HumanEval has two agreeing validations and a witness; agreement and exclusions reported |
| G7 Confirmatory audit | FAIL | E1/E2 complete on HumanEval (1 of 3 benchmarks, prereg 0003); tau2-bench and BFCL restart under a new amendment (D47) |
| G8 Repair | FAIL | E4 done on toybench, with its counts recomputed from rows (D60); HumanEval has graders with surviving variants and needs E4 |
| G9 Impact and cards | FAIL | E5 runner not built; toybench card only |
| G10 Claim integrity | PASS | claimcheck and freshness pass on README.md, docs/REPORT.md, and the card |
| G11 Preregistration | PASS | prereg 0001, 0002, and 0003 frozen and chained; confirmatory artifacts follow them |
| G12 Independent review | FAIL | the latest review (of 2d87aaa, 2026-11-12) predates HEAD, so the gate reads it as INVALID; its open items are closed or logged in docs/REVIEW_LOG.md. No review ran on 2026-12-23 |
| G13 Documentation | PASS | README.md follows section 11; docs/REPORT.md complete and within its word limit; citecheck verifies every reference |
| G14 Hygiene | PASS | secrets scan clean, cash 0, private/ untracked, no third-party evidence or model calls under artifacts/ (D61), third-party rows keyed (D44), tree clean |

## Now

main carries everything from this session (fast-forwarded, never forced) and is ready for public readers. A first-visitor audit by a read-only subagent drove a last README pass (D67): the first screen states the HumanEval result, the E0 negative result, and the false-reject null in plain words with their figures; one Status and roadmap section tells the tau2-bench and BFCL restart once; `make verify` is the visitor's check. The demo explains its own output, and the library API is documented and tested. CI runs on every push on Linux, pinned to what it last passed with (D69); the macOS demo passed for b23486a and now runs when started by hand (D68). The remaining gates need model-call days or a review, not code: tau2-bench and BFCL restart under a new amendment (G7), HumanEval needs E4 (G8), E5 needs its runner (G9), and G12 needs a review of the final head. G5 is a preregistered negative result and stays failed.

## Next three actions

1. Write and freeze the amendment that restarts E1/E2 on tau2-bench and BFCL under new stores, freezing code that includes the hardened sandbox (D48), before any of their data exists. Then run their rounds under the daily cap with `tools/e1_round.sh` and `tools/e1_worker_audit.sh`.
2. G12: the next independent review of HEAD, logging every non-blocking issue in docs/REVIEW_LOG.md.
3. Then E3 and E4 (HumanEval needs a decision, since its private evidence is lost, D47 point 4), the E5 runner, E6, and the grader cards.

## Usage to date

- cash_usd = 0. Single calls through the client wrapper (ledger): 9 on 2026-10-23 (demo); 60 on 2026-11-04 (demo re-recording and E0); 41 on 2026-11-11 (36 for E0 completion, adjudication, and E4 on toybench, plus the 5 HumanEval extraction requests of the first prereg 0003 round, which the ledger dates by request time), all within the daily cap at CAP_SHARE 0.2.
- Not in the ledger: 17 E1 round-1 extraction answers on 2026-11-11, all from audited model workers (D24) and all superseded by the amendment (D38, D39). Counting them, 2026-11-11 used 58 of the 60 allowed calls.
- 2026-11-12: one review run (of 2d87aaa); 58 single calls in the ledger, 11 of them BFCL answers ingested at 03:32 UTC, plus 2 incomplete answers set aside and re-asked. That is 60 of the 60 allowed, so no more calls until 2026-11-13.
- Review runs: one on 2026-11-04 (df55c18) and one on 2026-11-11 (5677b9f), each within the one-a-day cap.
- 2026-12-23: no single calls through the client wrapper and no review run. The day's work used implementer and audit subagents for code, which answer no model request.

## Needs Raj

0. **Durable private storage.** Everything under `private/` and `runs/` is lost whenever the cloud container is reclaimed. That is how the E1/E2 model stores of tau2-bench and BFCL and the HumanEval evidence were lost (D47). A durable copy kept outside the container, or an environment with persistent storage, would prevent it.
1. **Claude backend.** The cloud environment sets `ANTHROPIC_BASE_URL` and `CLAUDE_CODE_USE_CCR_V2`, which trip the billing guard, so no headless Claude subject or review runs can happen here (D2). Model work uses subagents instead (D17).
2. **Docker.** No Docker daemon here, so Terminal-Bench 2.0 is replaced by HumanEval (D18).
3. **References to check by hand** (scripted access blocked): the OpenAI SWE-bench Verified post (Cloudflare challenge). It is dropped from the docs unless you confirm it opens.
4. **Daily cap.** At CAP_SHARE 0.2 the wrapper allows 60 single calls a day, and E1/E2 with the amendment needs more than before (smaller batches for tau2-bench and BFCL), so the remaining experiments take several days of calls. Since Raj's message of 2026-11-11, a session heartbeat runs every 30 minutes, within the cap, and pushes verified steps; main is updated at each RELEASE-READY point (fast-forward or plain merge, never force).

5. **Third-party disclosure history (D43, D44).** HEAD's public HumanEval rows now carry keyed ids and no operator names, so they no longer expose any variant. The earlier rows, in history since 12ea1da, identify their tasks and let anyone regenerate the classical variants the graders accepted (evidence in `private/disclosure/2026-11-12-humaneval-ids.md`); model-proposed variants and witnesses were never exposed. Withdrawing the earlier rows needs a history rewrite, which only you can authorize.

6. **Repository settings for public visitors** (Claude must not change settings). The About description and topics are set. Private vulnerability reporting is still off (`gh api repos/raj200501/graderproof/private-vulnerability-reporting` returns `"enabled": false`), and SECURITY.md's main route depends on it: enable it under Settings, Code security. Optionally set the website field to the report (`docs/REPORT.md`).
7. **Commit credit.** Every commit on main is authored as Raj (65059626+raj200501@users.noreply.github.com), so each counts toward the contribution graph, except the 8 bootstrap commits of 2026-10-23, which are authored as "Claude <noreply@anthropic.com>". Re-crediting them would need a history rewrite and a force-push of main, which only Raj can authorize and which is not recommended for a public repository.
8. **CI notifications.** The two runs for 052b3ec and 6e56937 stay marked failed in the Actions history; re-running them would retry a macOS job that may again find no runner. Which Actions emails arrive is a personal GitHub setting (Settings, Notifications, Actions), which only you can change.

## Changed this turn

- CI failure emails stopped at their cause. Twice on 2026-12-23 GitHub found no macOS runner for the informational macOS job, which marked those runs failed although every Linux job passed. The macOS demo now runs when started by hand (D68).
- Everything that moves under the push-triggered workflow is pinned to what CI last passed with: the runner image, uv, the actions, git's object format, and the build backend. The `ci` job has a longer time limit, and two tests no longer depend on git's default format or on a half-second timer (D69). No date-dependent check was found with the clock up to three years ahead. Details in docs/LOG.md (goal_turn 11).
- For later pushes (D70): the exact binomial tails are correctly rounded, so both CI legs agree on every interval a new audit banks; `make preflight` runs every CI step locally; budget.toml warns about cap edits that would fail `make budget` for good.
- main fast-forwarded to the session branch after CI passed there (never forced).

## Blocked

Nothing.

## Backlog (suggestions for Raj, not ladder rungs)

- From the release audit (docs/LOG.md, 2026-11-12): widen `make secrets-scan` (more credential shapes, commit messages, history file names, a personal-data rule), and render the README's gate list from a banked fast-check artifact.

- A maintainer-side check for disclosures: with the key for one benchmark (sent privately with a disclosure draft), `tools/publish_rows.py` could confirm that each public keyed row matches the private evidence, so a maintainer can check a finding against this repository without the repository revealing it.

- A `graderproof check` pre-commit mode that runs only the deterministic operators on a single changed task in under a minute, so benchmark authors get feedback before CI.

- From the first-visitor audit (D67): bank the exact one-sided p-value of the HumanEval false-accept test in `artifacts/e1/tables.json` and report that hypothesis as decided, since Holm's step-down rejects any hypothesis whose p-value is at most alpha / 3 whatever tau2-bench and BFCL show (needs a DECISIONS entry first); and generate a one-page summary of `outbound/patches/toybench/` (the requirement each repair adds, the targets it rejects, the correct variants it still accepts), because each patch opens with the vendored checker rather than the fix.
