# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub's private vulnerability reporting for this repository ("Security" tab, "Report a vulnerability"). If that button is not shown, open an issue that says only that you have a security report, with no details, and the maintainer will arrange a private channel. Do not post details publicly. You will get an acknowledgement, and a fix or a written assessment, before anything is disclosed.

## Scope

graderproof runs third-party graders, task repositories, and benchmark scripts, and model-proposed variants of reference solutions. Reports about sandbox escapes, credential exposure, or the tool running untrusted code outside its sandbox are in scope.

## How untrusted code runs

| Backend | Isolation | Used for |
|---|---|---|
| bubblewrap (`bwrap`) | read-only view of the host; only the run's workspace writable; no network; private PID, IPC, and UTS namespaces; a fresh `/tmp`; every home directory, `/root`, `/run`, and graderproof's `private/` hidden; on a host that runs as root, the child drops to an unprivileged user (DECISIONS.md D48) | all third-party code |
| user and network namespace (`unshare -rn`) | no network, but no write isolation | tasks the user wrote, only by explicit choice (`--allow-unisolated`) |
| local | none beyond the scrubbed environment and limits | tests, and tasks the user wrote, by explicit choice (`--sandbox local`) |

Every backend runs the child with a scrubbed environment (no tokens, API keys, SSH agent, or cloud credentials; `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`) and limits on CPU time, memory, file size, output, and wall-clock time. A task marked `third_party = true` in its `task.toml` is refused under any backend that does not isolate writes. Every backend is probed before the first task runs, and a command that never started is reported as an infrastructure error, never scored as the grader's verdict.

## Known limitations

- Under bubblewrap the rest of the host stays visible read-only, so world-readable files outside the hidden directories can be read by sandboxed code. Run audits of untrusted graders in a disposable VM or container, as an unprivileged user, and keep secrets out of world-readable files.
- HumanEval's `reliability_guard()` is not a security boundary, as upstream says; isolation rests on bubblewrap.
- On macOS and other hosts without bubblewrap, graderproof can run its own demo tasks but refuses third-party tasks. On macOS the local backend sets no memory limit, because macOS refuses one ([D65](DECISIONS.md#d65-2026-12-23-the-local-backend-on-macos-sets-no-memory-limit)).

## Grader weaknesses found by graderproof

Task-level evidence about third-party benchmarks that are not yet fixed upstream (the variants, their witnesses, the grader output, and the model calls) is kept out of this repository, in a git-ignored `private/` directory. What is published is aggregate statistics and one row per audited task, with counts and flags. Variant rows carry keyed ids and no operator names (`tools/publish_rows.py`); an earlier version of the HumanEval rows, still in the history, used plain content hashes (DECISIONS.md D43 and D44). Disclosure to benchmark maintainers is handled by the repository owner, never automatically.
