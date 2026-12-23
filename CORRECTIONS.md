# Corrections

Every changed or withdrawn claim gets a dated entry here (non-negotiable 3): what was claimed, where, what changed, why, and the artifact behind the new claim.

## 2026-12-23: authorship and gate statements in README.md

README.md's "How this was built" said that every commit is authored under the maintainer's name and carries a Co-Authored-By trailer for Claude. The eight bootstrap commits of 2026-10-23 are authored by Claude, and two commits carry no trailer: the owner's commit of the brief and a merge made on GitHub. The sentence now says so.

Its Status section listed G2 (static quality) as passing. From e0992d9 until this correction, G2 failed on a `type: ignore` without a reason in tests/test_version.py, which `make ci` does not check. The comment now gives its reason, and `make test` runs G2's source scans (D67).

## 2026-12-23: E0 counted some solutions twice

docs/REPORT.md section 5.4 gives the number of E0 variants counted in the results (`e0.n_headline`, from `artifacts/e0/summary.json`) and the mean per-task mutation score (`e0.mutation_mean`). In dup-finder, sms-segments, and wrap-text, a model proposal was byte-identical to a classical variant of the same kind, and the audit executed and counted both, so one solution weighed twice in its task's mutation score and in the count (CQ-05). `tools/e0_duplicates.py` recomputes E0 with one copy of each and banks the result in `artifacts/e0/duplicates.json`. No task's false-accept or false-reject flag changes, so recall, precision, and every E0 rate stay as reported. The count drops by the repeated copies, the mutation scores of dup-finder and sms-segments move slightly (`tasks` in that file), and the mean is unchanged at two decimals. Section 5.4 now says so (`e0.dup_copies`, `e0.dup_mutation_mean`). The banked artifacts stay as banked, audits now skip such repeats (D54), and `make verify` re-derives the file. The same check cannot be run on the HumanEval audit, whose evidence was lost (D47).

## 2026-12-23: toybench card rows relabeled

The toybench grader card (docs/cards/toybench.md) labeled its first two rates "graders that accept at least one broken solution" and "graders that reject at least one correct solution". Both rates count flags before adjudication, including the flags the independent adjudicator ruled false positives (review item N10). The rows now say so. The card already gives precision before and after adjudication, and no number changes.

## 2026-11-25: tau2-bench and BFCL paused

README.md and docs/REPORT.md said that E1/E2 on tau2-bench and BFCL was under way under the daily call cap, and that E3 and E4 on HumanEval waited only for model calls. The cloud build container was reclaimed with the private model stores and evidence those steps depended on (D47). The documents now say that both audits are paused until they restart under a new amendment, and that E3 and E4 on HumanEval need the lost evidence. No number changes.

## 2026-11-12: the HumanEval headline reports the preregistered summaries

The release-sprint audit's README lens found these statements in README.md and docs/REPORT.md, as pushed in b078d7e and earlier. Each is corrected in the next commit, with new numbers rendered as claims from `artifacts/e1/tables.json` (`tools/e1_tables.py`, D46).

1. **Mutation score.** README.md's confirmatory HumanEval headline gave the mean per-task mutation score, which prereg 0002 does not name. The prereg names the median and interquartile range, which neither document reported. Both now report the median and IQR, and the mean is dropped from the headline.
2. **The E2 null.** The false-reject result had no interval and no word on how many preserving variants each task had. Both documents now give its exact 95% interval and the per-task range of counted preserving variants; docs/REPORT.md notes that the preregistered bootstrap interval is degenerate at zero.
3. **Review process.** README.md said that independent adversarial reviews block releases, but two release-ready points passed while the latest review was BLOCK. It now says that the gates cannot all pass until a review returns SHIP, and that the latest returned BLOCK.
4. **E4 caveat.** README.md's E4 highlight and table row now carry the caveat that the fresh variants are labeled by the same checks the repairs graft.
5. **Related work.** README.md described Checking the Checkers as an audit; it is a survey of verifier noise and robustness. It also listed Terminal-Bench among the benchmarks audited or adapted; HumanEval stands in for it (D18). A claim about EvalPlus's findings that `artifacts/citecheck.json` does not record is removed.
6. **What waits for what.** docs/REPORT.md said that E4 waits for survivors on the public benchmarks and that E3 to E6 wait for tau2-bench and BFCL. E3 and E4 on HumanEval wait only for model calls, and the Holm tests, E5, and E6 wait for the other two benchmarks.

## 2026-11-12: HumanEval variant rows republished with keyed ids

The entry below described the public HumanEval rows as exposing classical variants, including the ones the graders accepted. The public `artifacts/audit/humaneval/variants.jsonl` now carries keyed ids and no operator names (D44), and a regeneration of every classical variant from public data matches none of its rows. The earlier rows remain in the repository's history. README.md, docs/REPORT.md section 7.2, artifacts/README.md, docs/DATA.md, SECURITY.md, and the HumanEval and tau2-bench adapter notes now describe the keyed rows; SECURITY.md and the adapter notes had also said that only aggregates and hashes are published. No number changes.

## 2026-11-12: what the public artifacts reveal about third-party tasks

README.md (Responsible disclosure) said that, for third-party tasks not fixed upstream, this repository publishes only hashes of surviving variants and witnesses, and aggregate statistics. docs/REPORT.md section 7.2 said that task ids stay in `private/` and that public artifacts carry only task hashes and aggregates. artifacts/README.md and docs/DATA.md said the same.

These statements were wrong in two ways. The public rows of `artifacts/audit/humaneval/` identify their tasks, because their keys are hashes of the public task ids (by design, for G7). Their classical variant ids are hashes of deterministic edits of public data, so those variants can be recovered, including the ones the grader accepted. The documents now say so (D43). No number changes.

## 2026-11-11: corrections after the independent review of 5677b9f

The review in `artifacts/review/latest.json` (REVIEW: BLOCK) found the following errors in README.md, docs/REPORT.md, and docs/cards/toybench.md as pushed in c07ee5e and 5677b9f. Each is corrected in the next commit; the new numbers are claims rendered from the named artifacts.

1. **Excluded variants (review B1).** The documents described every excluded E0 variant as one with disagreeing validators. The excluded count also includes variants that both validators labeled the other way (status `rejected`). The two parts are now reported separately (`e0.n_disagreed` and `e0.n_rejected`, from `artifacts/e0/tables.json`, `validation`).
2. **Exact recall interval (review B2).** docs/REPORT.md section 5.1 said the upper end of the exact recall interval is below the 0.90 threshold. It is above it (`artifacts/e0/results.json`, `exact_intervals.recall`). The sentence now says that the point estimate, the preregistered criterion, is below the threshold while both intervals reach above it. H1 is still not met.
3. **What E4 repaired (review B3, and non-blocking N1).** README.md and docs/REPORT.md said the E4 repairs fixed every toybench grader that accepted a broken solution. For one of the repaired graders, the E0 adjudicator had ruled the surviving variant's flag a false positive, so that repair enforces a requirement the task text does not state. The claim now reads "graders with a surviving violating variant" and names the exception (`e4.tb.adjudicated_not_real`). The documents also now say that the generalization batch is labeled by the same requirement checks the repairs graft, so it measures coverage of those checks, not an independent judgment.
4. **Adjudication wording (review B5).** docs/REPORT.md said E0 ran exactly as preregistered and that the adjudicator ruled only on the witness's requirement. The adjudication prompt also allowed another explicitly stated requirement (D37). No ruling used that clause and no number changes; the deviation is now reported in section 5.3.
5. **Secondary outcomes (review B6).** Three exploratory outcomes listed in prereg 0001 were not reported: detection by task kind, the operators behind the detecting variants, and recall with reference-level timing flags counted. They are now in docs/REPORT.md section 5.2, from `artifacts/e0/tables.json` and `artifacts/e0/results.json`.

## 2026-11-11: E1/E2 now follow prereg 0003

README.md and docs/REPORT.md (as pushed in e4daee8) described E1/E2 as following `prereg/0002-e1e2-audit.md`, and docs/REPORT.md Appendix A said there were no amendment files. Answering the first E1 requests showed that the frozen code cut long task texts in model requests (D38), so `prereg/0003-e1e2-full-task-text.md` amends prereg 0002 before any E1/E2 data exists. Both documents now say so. No result changes: E1/E2 has none yet, and the E0 and E4 requests had no cut field (`artifacts/e1/clip_audit_round1.json`).
