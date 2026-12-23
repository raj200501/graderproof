# Outbound drafts

Drafts and patches prepared for Raj to review and send: disclosure drafts, upstream-ready grader patches, and release candidates. Nothing here is sent, posted, or published automatically (non-negotiable 8).

- `patches/toybench/`: the E4 repairs of the synthetic toybench graders, each with its validation log (`artifacts/e4/toybench/summary.json`). The tsv-transpose repair enforces a requirement whose flag the E0 adjudicator ruled a false positive, so it makes that grader stricter than its task text (docs/REPORT.md section 5.5).
- `patches/MANIFEST.json`: written with the first repair of a third-party task not yet fixed upstream; it holds the SHA-256 of each such patch, which stays under `private/outbound/patches/`. No third-party patch exists yet.
