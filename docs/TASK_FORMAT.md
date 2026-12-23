# Task format

graderproof audits tasks in one local format (called toybench, after the synthetic tasks it was first built for). Adapters convert public benchmarks into it from pinned commits ([HumanEval](adapters/humaneval.md), [BFCL](adapters/bfcl.md), [tau2-bench](adapters/tau2.md)). Writing a task by hand takes a few minutes; the five tasks in [examples/demo/](../examples/demo/) cover every kind except `data`.

## Layout

```text
<task>/
  task.toml        id, kind, timeout_s, [solution], [grader], optional third_party and [metadata]
  instruction.md   the task text: what a correct solution must do
  solution/        the reference solution, which the grader must accept
  grader/          the grading command; it accepts the solution if and only if it exits 0
  workspace/       optional files present in the workspace before the solution runs
  support/         optional environment files (env.py for trajectory tasks, run_solution.sh for data tasks)
```

Point `graderproof audit` at the directory that holds the task directories, not at a task.

## task.toml

```toml
id = "refund"            # unique within the benchmark
kind = "trajectory"      # script, module, trajectory, or data
timeout_s = 10           # wall-clock limit for each solution, grader, and probe run
third_party = false      # true for any code you did not write (see below)

[solution]
entry = "solve.sh"       # script tasks: the file to run (.sh with bash, .py with python3)
module = "classify"      # module tasks: the module that function-call probes import

[grader]
entry = "grade.py"       # the grading command, run from the workspace

[metadata]               # optional, free-form; kept in the task record
```

**`third_party = true`** marks code you did not write: a public benchmark's grader, a task repository, or a solution from elsewhere. graderproof then refuses any sandbox that does not isolate writes, so on Linux it needs bubblewrap. Leave it false only for tasks you wrote yourself.

## Kinds

- **script**: the solution entry runs in the workspace and leaves its outputs there. Its standard output is saved to the file named by `$GP_SOLUTION_STDOUT`, which the grader can read.
- **module**: the solution files are placed in the workspace and the grader imports them. Requirements may call functions of the module named by `[solution] module` (function-call probes).
- **trajectory**: the solution is `solution/trajectory.json`, a list of tool calls executed against `support/env.py`. The grader reads `.gp/state.json` (the final environment state) and `.gp/trajectory.json` (the calls made) in the workspace.
- **data**: the solution files are data, such as a tool-call list or a function call; `support/run_solution.sh` turns them into an outcome in the workspace. The public-benchmark adapters use this kind, with a grader that calls the benchmark's own grading code.

## Environment and execution

Solution and grader commands receive `GP_SOLUTION_DIR`, `GP_SUPPORT_DIR`, and, for the grader only, `GP_SOLUTION_STDOUT`, plus any variables an adapter adds (for example the path of a pinned benchmark checkout). Everything else in the environment is scrubbed: no tokens, keys, SSH agent, or cloud credentials.

Each execution starts in a fresh temporary directory, in this order: initial workspace, solution run, workspace snapshot, grader run, then function-call probes on a copy of the snapshot. Under bubblewrap the commands have no network, a read-only view of the host with home directories, `/root`, `/run`, and graderproof's `private/` directory hidden, and only the workspace writable; on a host that runs as root they run as an unprivileged user ([SECURITY.md](../SECURITY.md)).

## What graderproof needs from a task

- The grader must accept the reference solution, and do so on every run (graderproof runs it three times). A task whose grader rejects its own reference, or flips, is reported separately and is not scored.
- The task text must state the requirements. graderproof extracts checkable requirements from `instruction.md` and the reference outcome, so a requirement that the text never states cannot be tested, and a grader that enforces an unstated rule can look like a false reject.
- Outputs should be deterministic. A reference that writes the current time, for example, makes its requirements depend on when it runs.
