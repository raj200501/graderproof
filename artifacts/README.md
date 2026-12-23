# Artifacts

Banked results with provenance (git SHA, config hash, model IDs and revisions, seeds, timestamps, environment, exact command lines, and usage). Every result number in the README, docs/REPORT.md, and the grader cards is produced from files here by a committed script.

| Path | What it holds | Written by |
|---|---|---|
| `e0/` | E0 tool validity: `results.json` (recall, precision, intervals), `summary.json` (the audit), `tasks.jsonl` and `variants.jsonl` (per-task and per-variant rows), `adjudication.json`, `tables.json`, public evidence for the synthetic tasks | `graderproof audit` and `e0-score` from the frozen E0 worktree; `tools/e0_adjudicate.py`, `tools/e0_tables.py` |
| `audit/<benchmark>/` | E1/E2 audits of public benchmarks: `summary.json`, `tasks.jsonl`, keyed `variants.jsonl`, and `PUBLIC_ROWS.json` | `graderproof audit` from the frozen E1/E2 worktree; `tools/publish_rows.py` |
| `e1/` | `tables.json` (the preregistered per-benchmark summaries), the clip audits, and the model-worker transcript audits | `tools/e1_tables.py`, `tools/clip_audit.py`, `tools/transcript_audit.py` |
| `e4/<benchmark>/` | repairs and the generalization batch | `graderproof repair` |
| `model_calls/` | the public model stores (E0, E4 on toybench) and hash-only manifests of the private third-party stores | the client wrapper; `tools/store_manifest.py` |
| `figures/manifest.json` | the SHA-256 of every figure `make report` draws | `make report` |
| `prereg/` | the banked power calculation | `tools/power.py` |
| `usage/ledger.jsonl` | one line per ingested model call, with its request time and response SHA-256 | the client wrapper |
| `review/` | independent reviews (`latest.json` is written only by the reviewer) | the reviewer |
| `citecheck.json` | what the citation checker saw for each reference | the citation checker |

`docs/claims/spec.json` names the artifact and JSON path of every claim, and `docs/claims/registry.json` records each rendered value with its artifact's SHA-256.

Task-level evidence for third-party tasks not yet fixed upstream (witnesses, grader output, model calls) is not stored here; it lives in the git-ignored `private/` directory. The per-task audit rows here identify their tasks. Third-party variant rows carry keyed ids and no operator names (`tools/publish_rows.py`, `PUBLIC_ROWS.json`), so they cannot be matched to regenerated variants; an earlier version of the HumanEval rows in the history could be (D43, D44, CORRECTIONS.md).
