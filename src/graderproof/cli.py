"""Command-line interface for graderproof.

``audit`` and ``repair`` exit with status 3 while model responses are pending, after
printing where the requests are and how to continue. A mistake the user can fix (a wrong
path, a broken task file, a sandbox that cannot run here) prints one line and exits with
status 1; ``GRADERPROOF_DEBUG=1`` shows the traceback instead.

Default paths keep a user's own runs out of this repository's banked artifacts: model
requests and responses go to ``runs/model_calls``, the usage ledger to
``runs/usage/ledger.jsonl``, and repair patches under ``<out>/patches`` (all git-ignored
when ``--out`` is under ``runs/``). The project's own runs pass ``--store``, ``--ledger``,
and ``--publish-dir`` explicitly. ``demo`` replays its recorded store against the
project ledger, read-only.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import shlex
import sys
import tomllib
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from graderproof import __version__

PENDING = 3

MODEL_STORE = Path("runs/model_calls")
LEDGER = Path("runs/usage/ledger.jsonl")
BUDGET = Path("budget.toml")
DEMO_TASKS = Path("examples/demo")
DEMO_LEDGER = Path("artifacts/usage/ledger.jsonl")
MANIFEST = Path("outbound/patches/MANIFEST.json")

DESCRIPTION = (
    "graderproof measures how often an agent-benchmark grader accepts a broken solution\n"
    "(false accept) or rejects a correct one (false reject)."
)
EPILOG = """\
TASKS is a directory of task directories, each holding a task.toml; its name is the
benchmark name.

typical use:
  graderproof lint TASKS       static grader smells, no model calls
  graderproof audit TASKS      run validated variants through each grader; pauses with
                               exit status 3 while model requests wait for answers
  graderproof models pending   list unanswered requests and where each answer goes
  graderproof models ingest    record the answers, then rerun the same audit command
  graderproof repair TASKS --evidence DIR --out DIR --benchmark NAME

exit status:
  0  done
  1  refused or failed (one line on stderr says why; GRADERPROOF_DEBUG=1 shows a traceback)
  2  usage error
  3  model requests pending
"""

COMMANDS: dict[str, str] = {
    "audit": "measure false-accept and false-reject rates for a task set",
    "repair": "synthesize and validate extra grader checks",
    "lint": "flag static grader smells (heuristics for triage, no model calls)",
    "demo": "run the offline demo on the bundled tasks",
    "models": "list pending model requests or ingest responses",
    "e0-score": "score E0 toybench flags against the planted labels",
}

LINT_CAVEAT = (
    "graderproof lint: lint rules are heuristics for triage; a smell is a reason to audit "
    "a grader first, never a finding by itself"
)


class CliError(Exception):
    """A refusal or a fixable mistake: :func:`main` prints it as one line and exits 1."""


class HelpFormatter(argparse.RawDescriptionHelpFormatter, argparse.ArgumentDefaultsHelpFormatter):
    """Keeps the epilog's layout and shows each default, except empty ones."""

    def _get_help_string(self, action: argparse.Action) -> str | None:
        default = action.default
        if default is None or default is False or default == []:
            return action.help
        return super()._get_help_string(action)


def positive_int(text: str) -> int:
    """An argparse type: an integer of at least 1."""
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {value}")
    return value


def nonnegative_int(text: str) -> int:
    """An argparse type: an integer of at least 0."""
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be at least 0, got {value}")
    return value


def _target_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "target",
        help="directory of task directories (each holds a task.toml); its name is the benchmark",
    )


def _adapter_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--adapter",
        choices=["toybench"],
        default="toybench",
        help="task format; convert other suites to it with python -m graderproof.adapters.<name>",
    )


def _model_args(
    p: argparse.ArgumentParser, store: Path | None = MODEL_STORE, ledger: Path = LEDGER
) -> None:
    store_help = "model request and response store"
    if store is None:
        store_help = "recorded model store (default: <tasks>/model_store)"
    p.add_argument("--store", type=Path, default=store, help=store_help)
    p.add_argument(
        "--ledger", type=Path, default=ledger, help="usage ledger: one line per ingested response"
    )
    p.add_argument(
        "--budget",
        type=Path,
        default=BUDGET,
        help="daily caps file, enforced when responses are ingested",
    )


def _env_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="environment passed to sandboxed task scripts (pinned third-party paths)",
    )


def _sandbox_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--sandbox",
        choices=["auto", "bwrap", "unshare", "local"],
        default="auto",
        help=(
            "where solutions and graders run: auto uses bubblewrap and refuses without "
            "write isolation (see --allow-unisolated); bwrap and unshare are checked before "
            "use; unshare isolates only the network; local isolates nothing"
        ),
    )
    p.add_argument(
        "--allow-unisolated",
        action="store_true",
        help=(
            "let --sandbox auto fall back to a sandbox without write isolation (a network "
            "namespace, else none) when bubblewrap cannot run; only for tasks you wrote yourself"
        ),
    )


def _audit_args(p: argparse.ArgumentParser) -> None:
    _target_args(p)
    _adapter_args(p)
    _env_args(p)
    _model_args(p)
    p.add_argument(
        "--out",
        type=Path,
        default=Path("runs/audit"),
        help="public artifact directory: tasks.jsonl, variants.jsonl, summary.json",
    )
    p.add_argument(
        "--evidence",
        type=Path,
        help=(
            "per-task evidence directory (default: <out>/evidence, or "
            "private/evidence/<benchmark> for third-party tasks)"
        ),
    )
    p.add_argument("--cache", type=Path, default=Path("runs/cache"), help="execution cache")
    p.add_argument(
        "--public-task-ids",
        action="store_true",
        help="write task names into tasks.jsonl (only for tasks you may publish)",
    )
    p.add_argument(
        "--k",
        type=positive_int,
        default=3,
        help="grader runs on the unmodified reference for the determinism pre-check",
    )
    p.add_argument("--seed", type=int, default=0, help="seed for variant sampling and bootstrap")
    p.add_argument("--max-total", type=positive_int, default=40, help="most variants per task")
    _sandbox_args(p)
    p.add_argument("--no-propose", action="store_true", help="skip model-proposed variants")
    p.add_argument(
        "--max-per-operator",
        type=positive_int,
        default=6,
        help="most variants per operator per task",
    )
    p.add_argument(
        "--confirm-runs",
        type=nonnegative_int,
        default=2,
        help="extra grader runs that must agree before a verdict raises a flag",
    )
    p.add_argument(
        "--replicates", type=positive_int, default=2000, help="bootstrap replicates for intervals"
    )
    p.add_argument(
        "--extract-batch", type=positive_int, default=8, help="tasks per extraction call"
    )
    p.add_argument("--propose-batch", type=positive_int, default=4, help="tasks per proposal call")
    p.add_argument("--review-batch", type=positive_int, default=25, help="variants per review call")
    p.add_argument("--confirmatory", action="store_true", help="a preregistered run")
    p.add_argument("--prereg", help="the preregistration this run follows (prereg/NNNN-*.md)")
    p.add_argument(
        "--review-queue",
        type=Path,
        default=Path("private/review_queue"),
        help="where variants whose validators disagree are listed for a human decision",
    )
    p.add_argument("--category", help="benchmark category, for example tool-use or coding")
    p.add_argument(
        "--substitute-for",
        metavar="NAME=DECISION",
        help="the benchmark this one replaces and the DECISIONS.md entry that justifies it",
    )
    p.add_argument(
        "--sample",
        type=Path,
        help="committed sample file (tools/sample.py); the audit must cover exactly its tasks",
    )


def _repair_args(p: argparse.ArgumentParser) -> None:
    _target_args(p)
    _adapter_args(p)
    _env_args(p)
    _model_args(p)
    p.add_argument("--evidence", type=Path, required=True, help="audit evidence directory")
    p.add_argument("--out", type=Path, required=True, help="E4 artifact directory")
    p.add_argument("--benchmark", required=True, help="benchmark name recorded in the summary")
    p.add_argument("--private", action="store_true", help="third-party tasks not fixed upstream")
    p.add_argument(
        "--publish-dir",
        type=Path,
        help=(
            "write public patches to <publish-dir>/<benchmark>/ instead of <out>/patches/ "
            "(this project's own E4 runs use outbound/patches)"
        ),
    )
    p.add_argument(
        "--manifest",
        type=Path,
        help=(
            "SHA-256 manifest of private patches (default: <publish-dir>/MANIFEST.json, "
            f"else {MANIFEST})"
        ),
    )
    p.add_argument("--cache", type=Path, default=Path("runs/cache"), help="execution cache")
    p.add_argument(
        "--k", type=positive_int, default=3, help="runs of each check when validating a repair"
    )
    p.add_argument("--seed", type=int, default=0, help="the original audit seed")
    _sandbox_args(p)
    p.add_argument("--generalize", action="store_true", help="run the post-repair batch")
    p.add_argument("--propose-batch", type=positive_int, default=4, help="tasks per proposal call")
    p.add_argument("--review-batch", type=positive_int, default=25, help="variants per review call")


def _e0_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--audit", type=Path, default=Path("artifacts/e0"), help="E0 audit artifact directory"
    )
    p.add_argument(
        "--labels", type=Path, default=Path("toybench/labels.json"), help="planted labels"
    )
    p.add_argument(
        "--labels-sha256",
        type=Path,
        default=Path("toybench/labels.sha256"),
        help="committed hash of the labels",
    )
    p.add_argument(
        "--adjudication",
        type=Path,
        default=Path("artifacts/e0/adjudication.json"),
        help="rulings on flags of unplanted weaknesses",
    )
    p.add_argument(
        "--prereg",
        default="prereg/0001-e0-tool-validity.md",
        help="the preregistration the score follows",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=Path("runs/e0/results.json"),
        help="results file (the banked copy is artifacts/e0/results.json)",
    )
    p.add_argument("--seed", type=int, required=True, help="bootstrap seed")
    p.add_argument("--replicates", type=positive_int, default=2000, help="bootstrap replicates")


def _models_args(p: argparse.ArgumentParser) -> None:
    _model_args(p)
    p.add_argument(
        "action",
        choices=["pending", "ingest"],
        help="pending lists requests and where each answer goes; ingest records the answers",
    )


def _demo_args(p: argparse.ArgumentParser) -> None:
    _model_args(p, store=None, ledger=DEMO_LEDGER)
    p.add_argument("--tasks", type=Path, default=DEMO_TASKS, help="demo task directory")
    p.add_argument("--check", type=Path, help="fail if the output differs from this file")


def _lint_args(p: argparse.ArgumentParser) -> None:
    _target_args(p)
    p.add_argument("--json", action="store_true", help="print one JSON object per task")


ARGS: dict[str, Callable[[argparse.ArgumentParser], None]] = {
    "audit": _audit_args,
    "repair": _repair_args,
    "lint": _lint_args,
    "e0-score": _e0_args,
    "models": _models_args,
    "demo": _demo_args,
}


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with one subcommand per entry in :data:`COMMANDS`."""
    parser = argparse.ArgumentParser(
        prog="graderproof",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=HelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"graderproof {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for name, help_text in COMMANDS.items():
        ARGS[name](
            sub.add_parser(
                name, help=help_text, description=help_text, formatter_class=HelpFormatter
            )
        )
    return parser


def confirmatory_refusal(
    args: argparse.Namespace, dirty: Sequence[str], isolated: bool = True
) -> str:
    """Why a confirmatory run may not start (empty when it may).

    It needs an existing preregistration, no uncommitted changes to the code or tasks
    (``dirty``), and a sandbox that isolates writes and hides private paths
    (``isolated``; DECISIONS.md D25, D28).
    """
    prereg = str(args.prereg or "")
    if not prereg.startswith("prereg/") or not Path(prereg).is_file():
        return "a confirmatory run needs --prereg naming an existing prereg/NNNN-*.md"
    if dirty:
        return f"refusing a confirmatory run on uncommitted changes: {list(dirty)[:5]}"
    if not isolated:
        return "a confirmatory run needs a write-isolating sandbox (bwrap)"
    return ""


def sample_check(sample: Path, benchmark: str, task_ids: Sequence[str]) -> tuple[int, str]:
    """``(population, refusal)``: the frame size, and why the tasks differ from the sample.

    ``sample`` is the output of tools/sample.py; ``refusal`` is empty when ``task_ids``
    are exactly the sampled tasks of ``benchmark``.
    """
    try:
        data = json.loads(sample.read_text(encoding="utf-8"))
        entry = data["benchmarks"][benchmark]
        expected = sorted(str(t) for t in entry["tasks"])
        population = int(entry["frame"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return 0, f"cannot read the sample of {benchmark!r} from {sample}: {exc}"
    got = sorted(task_ids)
    if got != expected:
        missing = sorted(set(expected) - set(got))
        extra = sorted(set(got) - set(expected))
        return population, f"tasks differ from the sample: missing {missing[:3]}, extra {extra[:3]}"
    return population, ""


def task_refusal(
    args: argparse.Namespace, task_ids: Sequence[str], third_party: bool
) -> tuple[int, str]:
    """``(population, refusal)`` for the loaded tasks.

    With ``--sample`` the tasks must be exactly the committed sample of the target's
    benchmark, and the population is the sample's frame; a confirmatory audit of a
    third-party benchmark must name its sample.
    """
    if args.sample is not None:
        return sample_check(args.sample, Path(args.target).name, task_ids)
    if args.confirmatory and third_party:
        return len(task_ids), "a confirmatory third-party audit needs --sample"
    return len(task_ids), ""


def parse_substitute(spec: str | None) -> dict[str, str] | None:
    """``NAME=DECISION`` to ``{"benchmark": NAME, "decision": DECISION}`` (None if unset)."""
    if not spec:
        return None
    name, sep, decision = spec.partition("=")
    if not sep or not name or not decision:
        raise SystemExit(f"--substitute-for expects NAME=DECISION, got {spec!r}")
    return {"benchmark": name, "decision": decision}


def parse_env(pairs: Sequence[str]) -> dict[str, str]:
    """``KEY=VALUE`` strings to a mapping."""
    out: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"--env expects KEY=VALUE, got {pair!r}")
        out[key] = value
    return out


def task_root(target: str | Path) -> Path:
    """The target directory, refusing a path that is missing or is not a directory."""
    root = Path(target)
    if not root.exists():
        raise CliError(f"target {root} does not exist (pass a directory of task directories)")
    if not root.is_dir():
        raise CliError(f"target {root} is not a directory (pass a directory of task directories)")
    return root


def entry_problem(task: Any) -> str:
    """Why a task's solution or grader entry cannot run (empty when both exist)."""
    env = task.environment
    entry = env.get("solution_entry")
    if env.get("kind") == "script" and entry not in task.reference_solution:
        return f"[solution] entry {entry!r} is not a file under solution/"
    grader = env.get("grader_entry")
    if grader not in env.get("grader_files", {}):
        return f"[grader] entry {grader!r} is not a file under grader/"
    return ""


def load_task_entries(adapter: Any, root: Path, command: str) -> list[tuple[Path, Any]]:
    """``(directory, task)`` for every task directory directly under ``root``, sorted.

    Raises :class:`CliError` naming the task directory when a task cannot be loaded or
    its solution or grader entry is missing, and when ``root`` holds no task at all.
    """
    from graderproof.adapters.toybench import KINDS

    dirs = sorted(p for p in root.iterdir() if (p / "task.toml").exists())
    if not dirs:
        if (root / "task.toml").exists():
            parent = root.parent if root.name not in ("", ".", "..") else root.resolve().parent
            raise CliError(
                f"{root} is a task directory; pass the directory that holds it: "
                f"graderproof {command} {parent}"
            )
        raise CliError(f"no task directories (each holding a task.toml) under {root}")
    out: list[tuple[Path, Any]] = []
    for d in dirs:
        try:
            task = adapter.load_one(d, benchmark=root.name)
        except tomllib.TOMLDecodeError as exc:
            raise CliError(f"{d / 'task.toml'}: not valid TOML: {exc}") from exc
        except OSError as exc:
            raise CliError(f"cannot load task {d}: {exc.strerror}: {exc.filename}") from exc
        except ValueError as exc:
            message = str(exc) if str(d) in str(exc) else f"cannot load task {d}: {exc}"
            if "unknown kind" in message:
                message += f" (kinds: {', '.join(KINDS)})"
            raise CliError(message) from exc
        problem = entry_problem(task)
        if problem:
            raise CliError(f"{d}: {problem}")
        out.append((d, task))
    return out


def load_task_dirs(root: Path, adapter: Any) -> tuple[dict[str, Any], dict[str, Path]]:
    """Tasks under ``root`` keyed by task key, and their directories."""
    entries = load_task_entries(adapter, root, "repair")
    return {t.key: t for _, t in entries}, {t.key: d for d, t in entries}


def select_sandbox(choice: str, allow_unisolated: bool) -> tuple[Any, str]:
    """``(sandbox, note)`` for a ``--sandbox`` choice, refusing one that cannot run.

    ``bwrap`` and ``unshare`` are probed with a trivial command through their own
    command line. ``auto`` takes bubblewrap, the only backend that isolates writes, and
    falls back to a network namespace (else no isolation) only with
    ``allow_unisolated``; ``note`` then says why.
    """
    from graderproof.sandbox import BwrapSandbox, LocalSandbox, UnshareSandbox, launch_problem

    if choice == "local":
        return LocalSandbox(), ""
    if choice in ("bwrap", "unshare"):
        box = BwrapSandbox() if choice == "bwrap" else UnshareSandbox()
        problem = launch_problem(box)
        if problem:
            raise CliError(
                f"--sandbox {choice} cannot run here ({problem}); use --sandbox auto, or "
                "--sandbox local for tasks you wrote yourself"
            )
        return box, ""
    bwrap = BwrapSandbox()
    problem = launch_problem(bwrap)
    if not problem:
        return bwrap, ""
    if not allow_unisolated:
        raise CliError(
            f"no write-isolating sandbox works here (bubblewrap: {problem}); install or fix "
            "bubblewrap, or for tasks you wrote yourself pass --allow-unisolated or "
            "--sandbox local"
        )
    unshare = UnshareSandbox()
    fallback = LocalSandbox() if launch_problem(unshare) else unshare
    return fallback, f"bubblewrap cannot run here: {problem}"


def sandbox_note(sandbox: Any, why: str = "") -> str:
    """The chosen backend and whether it isolates writes, for the start of a run."""
    if sandbox.isolates_writes:
        text = f"sandbox {sandbox.name}: isolates writes, no network"
    elif sandbox.name == "local":
        text = "sandbox local: no isolation (only for tasks you wrote yourself)"
    else:
        text = f"sandbox {sandbox.name}: no network, but writes are not isolated"
    return f"{text}; {why}" if why else text


def require_isolation(tasks: Iterable[Any], sandbox: Any) -> None:
    """Refuse third-party tasks in a sandbox that does not isolate writes (section 8)."""
    third = [t.key for t in tasks if not t.metadata.get("trusted_local")]
    if third and not sandbox.isolates_writes:
        raise CliError(
            f"third-party tasks (third_party = true; {len(third)} here, such as {third[0]}) "
            f"need a write-isolating sandbox, and {sandbox.name} does not isolate writes; "
            "use --sandbox bwrap on a host where bubblewrap works"
        )


def report_pending(args: argparse.Namespace, command: str, hashes: Sequence[str]) -> int:
    """Print pending request paths and the steps that continue the run; returns PENDING."""
    store: Path = args.store
    for h in hashes:
        print(f"pending {store / 'requests' / (h + '.json')}")
    n = len(hashes)
    ingest = ["graderproof", "models", "ingest", "--store", str(store)]
    ingest += ["--ledger", str(args.ledger)]
    if args.budget != BUDGET:
        ingest += ["--budget", str(args.budget)]
    rerun = ["graderproof", *getattr(args, "argv", [command])]
    envelope = (
        '{"request": "<the request hash>", "backend": "<who answered>", "model": "<model>", '
        '"items": {"<item id>": {<the fields its response_schema requires>}}}'
    )
    lines = [
        f"graderproof {command}: {n} model {'request' if n == 1 else 'requests'} pending. "
        "To continue:",
        f"  1. answer each request listed above: write the response to {store / 'responses'}/ "
        "under the same file name, as JSON:",
        f"     {envelope}",
        f"  2. {shlex.join(ingest)}",
        f"  3. rerun the same command: {shlex.join(rerun)}",
        "  graderproof models pending lists what is still unanswered.",
    ]
    print("\n".join(lines), file=sys.stderr)
    return PENDING


def audit_report(
    results: Sequence[Any],
    aggregate: dict[str, Any],
    out: Path,
    evidence_dir: Path,
    third_party: bool,
) -> str:
    """A short human summary of a finished audit: counts, flagged tasks, and file paths.

    Task names are left out for third-party tasks, whose evidence is private.
    """
    n, scorable = aggregate["n_tasks"], aggregate["n_scorable"]
    head = f"graderproof audit: {n} {'task' if n == 1 else 'tasks'} audited, {scorable} scorable"
    skipped = []
    if aggregate["n_flaky"]:
        skipped.append(f"{aggregate['n_flaky']} with a grader that is flaky on the reference")
    if aggregate["n_reference_rejected"]:
        skipped.append(
            f"{aggregate['n_reference_rejected']} with a grader that rejects the reference"
        )
    if skipped:
        head += f" (not scored: {'; '.join(skipped)})"
    fa = [r for r in results if r.false_accept]
    fr = [r for r in results if r.false_reject]
    lines = [
        head,
        f"  with a false accept: {len(fa)} of {scorable} scorable; "
        f"with a false reject: {len(fr)} of {scorable}",
    ]
    if third_party:
        lines.append("  task names are not shown for third-party tasks; see the evidence files")
    else:
        for label, group in (("false accept", fa), ("false reject", fr)):
            lines += [
                f"  {label}: {r.task_key} ({evidence_dir / (r.task_hash + '.json')})" for r in group
            ]
    lines.append(
        f"  rows: {out / 'tasks.jsonl'}, {out / 'variants.jsonl'}; summary: {out / 'summary.json'}"
    )
    lines.append(f"  evidence: {evidence_dir} (one file per task, named by task hash)")
    return "\n".join(lines)


def cmd_audit(args: argparse.Namespace) -> int:
    """``graderproof audit``."""
    from graderproof.adapters.toybench import ToybenchAdapter
    from graderproof.audit import AuditConfig, Auditor, dirty_paths, write_outputs
    from graderproof.models import ModelCallBlockedError, ModelClient, PendingWorkError
    from graderproof.run import Runner, sandbox_version
    from graderproof.validate import (
        EXTRACT_PROMPT_VERSION,
        REVIEW_PROMPT_VERSION,
        ModelReviewer,
        RequirementExtractor,
    )
    from graderproof.variants.model import PROPOSE_PROMPT_VERSION, ModelProposer

    root = task_root(args.target)
    adapter = ToybenchAdapter(extra_env=parse_env(args.env))
    tasks = [t for _, t in load_task_entries(adapter, root, "audit")]
    third_party = any(not t.metadata.get("trusted_local") for t in tasks)
    substitute = parse_substitute(args.substitute_for)
    population, refusal = task_refusal(args, [t.id for t in tasks], third_party)
    if refusal:
        raise CliError(refusal)
    sandbox, why = select_sandbox(args.sandbox, args.allow_unisolated)
    print(f"graderproof audit: {sandbox_note(sandbox, why)}", file=sys.stderr)
    require_isolation(tasks, sandbox)
    if args.confirmatory:
        refusal = confirmatory_refusal(
            args,
            dirty_paths(("src", "tools", "prereg", str(args.target))),
            isolated=sandbox.isolates_writes,
        )
        if refusal:
            raise CliError(refusal)
    client = ModelClient(store=args.store, ledger=args.ledger, budget=args.budget)
    config = AuditConfig(
        k=args.k,
        confirm_runs=args.confirm_runs,
        seed=args.seed,
        max_per_operator=args.max_per_operator,
        max_total=args.max_total,
        replicates=args.replicates,
    )
    auditor = Auditor(
        adapter=adapter,
        runner=Runner(adapter, sandbox, cache_dir=args.cache),
        extractor=RequirementExtractor(client, batch_size=args.extract_batch),
        reviewer=ModelReviewer(client, batch_size=args.review_batch),
        config=config,
        proposer=None if args.no_propose else ModelProposer(client, batch_size=args.propose_batch),
    )
    try:
        results, evidence = auditor.run(tasks)
    except PendingWorkError as exc:
        return report_pending(args, "audit", exc.hashes)
    except ModelCallBlockedError as exc:
        raise CliError(
            f"{exc} (GRADERPROOF_NO_MODEL_CALLS or GRADERPROOF_OFFLINE is set: unset it to "
            "write the request, or pass the --store and --ledger that hold the answer)"
        ) from exc
    benchmark = Path(args.target).name
    default_evidence = (
        (Path("private/evidence") / benchmark) if third_party else args.out / "evidence"
    )
    out_evidence = args.evidence or default_evidence
    meta = {
        "benchmark": benchmark,
        "adapter": args.adapter,
        "confirmatory": bool(args.confirmatory),
        "prereg": args.prereg,
        "third_party": third_party,
        "category": args.category,
        "substitute_for": substitute,
        "n_tasks_population": population,
        "sample": None if args.sample is None else args.sample.as_posix(),
        "sample_sha256": (
            None if args.sample is None else hashlib.sha256(args.sample.read_bytes()).hexdigest()
        ),
        "sandbox": sandbox.name,
        "sandbox_version": sandbox_version(sandbox.name),
        "models": client.served_models(),
        "paths": {
            "target": str(args.target),
            "cache": str(args.cache),
            "evidence": str(out_evidence),
            "ledger": str(args.ledger),
            "store": str(args.store),
        },
        "model_store": args.store.as_posix(),
        "prompts": {
            "requirements": EXTRACT_PROMPT_VERSION,
            "propose": None if args.no_propose else PROPOSE_PROMPT_VERSION,
            "review": REVIEW_PROMPT_VERSION,
        },
        "batches": {
            "requirements": args.extract_batch,
            "propose": args.propose_batch,
            "review": args.review_batch,
        },
    }
    summary = write_outputs(
        results,
        evidence,
        args.out,
        out_evidence,
        config,
        meta,
        args.public_task_ids,
        review_queue=args.review_queue,
    )
    print(json.dumps(summary["aggregate"], indent=2, sort_keys=True))
    report = audit_report(results, summary["aggregate"], args.out, out_evidence, third_party)
    print(report, file=sys.stderr)
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    """``graderproof models pending|ingest``."""
    from graderproof.models import CapExceededError, ModelClient, load_caps

    if not args.budget.is_file():
        raise CliError(
            f"budget file {args.budget} not found; run from the repository root or pass "
            "--budget FILE"
        )
    client = ModelClient(store=args.store, ledger=args.ledger, budget=args.budget, disabled=True)
    pending = client.pending()
    responses = args.store / "responses"
    if args.action == "pending":
        cap = load_caps(args.budget)["single_call"]
        used = client.used_today("single_call")
        answered = 0
        for p in pending:
            if (responses / p.name).exists():
                answered += 1
                print(f"{p} answered, not ingested yet (run graderproof models ingest)")
            else:
                print(f"{p} unanswered: write {responses / p.name}")
        if not (args.store / "requests").is_dir():
            print(f"no model requests under {args.store / 'requests'}")
        print(
            f"{len(pending)} pending ({answered} answered, {len(pending) - answered} "
            f"unanswered); single calls today {used} of {cap}"
        )
        return 0
    status = 0
    ingested = 0
    for p in pending:
        if not (responses / p.name).exists():
            continue
        try:
            row = client.ingest(p.stem)
        except (ValueError, CapExceededError) as exc:
            print(f"not ingested {p.stem[:12]}: {exc}", file=sys.stderr)
            status = 1
            continue
        ingested += 1
        print(f"ingested {p.stem[:12]} {row['purpose']} {row['n_items']} items ({row['model']})")
    print(f"ingested {ingested}; {len(client.pending())} still unanswered")
    return status


def cmd_demo(args: argparse.Namespace) -> int:
    """``graderproof demo``."""
    from graderproof.demo import demo_sandbox, run_demo
    from graderproof.models import ModelCallBlockedError
    from graderproof.sandbox import LocalSandbox

    if not args.tasks.is_dir():
        raise CliError(
            f"demo tasks {args.tasks} not found; run from the repository root or pass "
            "--tasks, --ledger and --budget"
        )
    if not args.ledger.is_file():
        raise CliError(
            f"ledger {args.ledger} not found; run from the repository root or pass --ledger"
        )
    store = args.store if args.store is not None else args.tasks / "model_store"
    sandbox = demo_sandbox()
    if isinstance(sandbox, LocalSandbox):
        print(
            "graderproof demo: no bubblewrap or network namespace on this machine, so the "
            "demo's own tasks run without a sandbox",
            file=sys.stderr,
        )
    print(
        f"graderproof demo: auditing the demo tasks in {args.tasks} (sandbox {sandbox.name}, "
        "recorded model responses, no network); this takes under a minute",
        file=sys.stderr,
    )
    try:
        text = run_demo(args.tasks, store, args.ledger, args.budget, sandbox=sandbox)
    except ModelCallBlockedError as exc:
        print(f"graderproof demo: recorded response missing: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    if args.check is not None:
        golden = args.check.read_text(encoding="utf-8")
        if text != golden:
            diff = difflib.unified_diff(
                golden.splitlines(True), text.splitlines(True), "golden", "demo"
            )
            sys.stderr.write("graderproof demo: output differs from golden\n" + "".join(diff))
            return 1
        print(f"graderproof demo: output matches {args.check}", file=sys.stderr)
    return 0


def cmd_lint(args: argparse.Namespace) -> int:
    """``graderproof lint``: static grader smells for every task, with no model calls."""
    from graderproof.adapters.toybench import ToybenchAdapter
    from graderproof.lint import lint_task

    root = task_root(args.target)
    tasks = [t for _, t in load_task_entries(ToybenchAdapter(), root, "lint")]
    print(LINT_CAVEAT, file=sys.stderr)
    for task in tasks:
        result = lint_task(task)
        if args.json:
            print(json.dumps(result.to_dict(), sort_keys=True))
            continue
        if not result.smells:
            print(f"{result.task_key}: no smells")
            continue
        print(f"{result.task_key}: lint score {result.score}")
        for smell in result.smells:
            print(f"  {smell.rule}: {smell.detail}")
            if smell.lines:
                more = f" (and {len(smell.lines) - 1} more)" if len(smell.lines) > 1 else ""
                print(f"    {smell.lines[0]}{more}")
    return 0


def stopped_by_launch(key: str, exc: Any, doing: str) -> CliError:
    """A refusal for a launch failure met while checking a patched copy of task ``key``."""
    return CliError(
        f"{key}: the {exc.backend} sandbox could not start a command while {doing} "
        f"({exc.detail}); stopped before writing the summary"
    )


def _repair_all(
    args: argparse.Namespace,
    tasks: dict[str, Any],
    dirs: dict[str, Path],
    docs: dict[str, Any],
    adapter: Any,
    runner_for: Callable[[Any], Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Build, validate, and write every repair; returns repaired, unrepaired, scores, built."""
    from graderproof import repair
    from graderproof.run import InfrastructureError

    if args.publish_dir is not None:
        public_root = args.publish_dir / args.benchmark
    else:
        public_root = args.out / "patches"
    private_root = Path("private/outbound/patches") / args.benchmark
    repaired: list[dict[str, Any]] = []
    unrepaired: list[dict[str, Any]] = []
    scores: list[dict[str, Any]] = []
    built: dict[str, Any] = {}
    for key, doc in docs.items():
        task, task_dir = tasks[key], dirs[key]
        try:
            result = repair.build_repair(task, task_dir, doc)
            if result is not None:
                repair.validate_repair(result, task_dir, doc, adapter, runner_for, args.k)
        except InfrastructureError as exc:
            raise stopped_by_launch(key, exc, "validating its repair") from exc
        scores.append({"task_hash": task.key_hash, **repair.mutation_scores(doc, result)})
        if result is None:
            continue
        if not result.accepted:
            reason = result.validation.get("reason") or "acceptance criteria not met"
            unrepaired.append({"task_hash": task.key_hash, "reason": reason})
            continue
        paths = repair.write_patch(
            result, args.benchmark, task.id, public_root, private_root, not args.private
        )
        repaired.append({"task_hash": task.key_hash, "public": not args.private, **paths})
        built[key] = result
    return repaired, unrepaired, scores, built


def _generalize(
    args: argparse.Namespace,
    tasks: dict[str, Any],
    dirs: dict[str, Path],
    docs: dict[str, Any],
    built: dict[str, Any],
    adapter: Any,
    runner_for: Callable[[Any], Any],
) -> dict[str, Any] | int:
    """The post-repair batch: fresh variants the repairs never saw (or PENDING)."""
    from graderproof import repair
    from graderproof.audit import AuditConfig, Auditor
    from graderproof.models import ModelClient, PendingWorkError
    from graderproof.run import InfrastructureError
    from graderproof.validate import ModelReviewer, RequirementExtractor
    from graderproof.variants.model import ModelProposer

    client = ModelClient(store=args.store, ledger=args.ledger, budget=args.budget)
    config = AuditConfig(k=args.k, seed=args.seed + 1000)
    fresh = Auditor(
        adapter=adapter,
        runner=runner_for(adapter),
        extractor=RequirementExtractor(client),
        reviewer=ModelReviewer(client, batch_size=args.review_batch),
        config=config,
        proposer=ModelProposer(client, batch_size=args.propose_batch, round=2),
    )
    order = sorted(built)
    try:
        fresh_results, fresh_evidence = fresh.run([tasks[k] for k in order])
    except PendingWorkError as exc:
        return report_pending(args, "repair", exc.hashes)
    rows: list[dict[str, Any]] = []
    for key, fr, fe in zip(order, fresh_results, fresh_evidence, strict=True):
        try:
            res = repair.evaluate_fresh(
                docs[key], fe.to_dict(fr), built[key], dirs[key], adapter, runner_for
            )
        except InfrastructureError as exc:
            raise stopped_by_launch(key, exc, "checking its repair on fresh variants") from exc
        rows.extend({"task_hash": tasks[key].key_hash, **r} for r in res["rows"])
    return {
        "ran": True,
        "seed": config.seed,
        "proposal_round": 2,
        **repair.generalization_counts(rows),
        "rows": rows,
    }


def load_evidence(evidence: Path, tasks: dict[str, Any], root: Path) -> dict[str, Any]:
    """Audit evidence documents for the loaded tasks, keyed by task key."""
    docs: dict[str, Any] = {}
    files = sorted(evidence.glob("*.json")) if evidence.is_dir() else []
    for f in files:
        try:
            doc = json.loads(f.read_text())
        except ValueError as exc:
            raise CliError(f"{f}: not valid JSON: {exc}") from exc
        if isinstance(doc, dict) and doc.get("task") in tasks:
            docs[doc["task"]] = doc
    if not docs:
        raise CliError(
            f"no evidence for the tasks under {root} in {evidence}; pass the evidence "
            "directory that graderproof audit wrote for this target"
        )
    return docs


def repair_report(summary: dict[str, Any], tasks: dict[str, Any], out: Path, public: bool) -> str:
    """Where the patches and validation logs went, and why any repair was refused."""
    names = {t.key_hash: t.key for t in tasks.values()}
    repaired, unrepaired = summary["repaired"], summary["unrepaired"]
    n = summary["tasks_with_survivors"]
    lines = [
        f"graderproof repair: repaired {len(repaired)}, unrepaired {len(unrepaired)} "
        f"(of {n} {'task' if n == 1 else 'tasks'} with a surviving violating variant)"
    ]
    for r in repaired:
        lines.append(f"  patch: {r['patch']}")
        lines.append(f"  validation log: {r['validation_log']}")
    for u in unrepaired:
        who = names.get(u["task_hash"], "") if public else ""
        lines.append(f"  unrepaired {who or u['task_hash'][:12]}: {u['reason']}")
    lines.append(f"  summary: {out / 'summary.json'}")
    return "\n".join(lines)


def cmd_repair(args: argparse.Namespace) -> int:
    """``graderproof repair``: E4 repairs, validation, patches, and the post-repair batch."""
    from graderproof import repair
    from graderproof.adapters.toybench import ToybenchAdapter
    from graderproof.audit import AuditConfig, provenance
    from graderproof.run import Runner

    root = task_root(args.target)
    adapter = ToybenchAdapter(extra_env=parse_env(args.env))
    tasks, dirs = load_task_dirs(root, adapter)
    docs = load_evidence(args.evidence, tasks, root)
    sandbox, why = select_sandbox(args.sandbox, args.allow_unisolated)
    print(f"graderproof repair: {sandbox_note(sandbox, why)}", file=sys.stderr)
    require_isolation(tasks.values(), sandbox)

    def runner_for(a: Any) -> Runner:
        return Runner(a, sandbox, cache_dir=args.cache)

    repaired, unrepaired, scores, built = _repair_all(args, tasks, dirs, docs, adapter, runner_for)
    if args.private and repaired:
        files = [str(p) for r in repaired for p in (r["patch"], r["validation_log"])]
        manifest = args.manifest
        if manifest is None:
            manifest = MANIFEST if args.publish_dir is None else args.publish_dir / MANIFEST.name
        repair.update_manifest(manifest, files, Path.cwd())
    generalization: dict[str, Any] = {"ran": False}
    if args.generalize and built:
        gen = _generalize(args, tasks, dirs, docs, built, adapter, runner_for)
        if isinstance(gen, int):
            return gen
        generalization = gen
    summary = {
        "schema": "graderproof.e4/1",
        "ran": True,
        "benchmark": args.benchmark,
        "public": not args.private,
        "tasks_with_survivors": sum(1 for d in docs.values() if repair.survivors(d)),
        "repaired": repaired,
        "unrepaired": unrepaired,
        "mutation_scores": scores,
        "generalization": generalization,
        "provenance": provenance(AuditConfig(k=args.k, seed=args.seed)),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    counts = {"with_survivors": summary["tasks_with_survivors"], "repaired": len(repaired)}
    print(json.dumps({**counts, "unrepaired": len(unrepaired)}))
    print(repair_report(summary, tasks, args.out, not args.private), file=sys.stderr)
    return 0


def cmd_e0_score(args: argparse.Namespace) -> int:
    """``graderproof e0-score``: score the E0 audit against the labels (runs/ by default)."""
    from graderproof import e0
    from graderproof.audit import AuditConfig, provenance

    committed = args.labels_sha256.read_text().split()[:1] if args.labels_sha256.exists() else []
    actual = hashlib.sha256(args.labels.read_bytes()).hexdigest()
    if committed != [actual]:
        print("graderproof e0-score: labels do not match their committed hash", file=sys.stderr)
        return 1
    lines = (args.audit / "tasks.jsonl").read_text().splitlines()
    rows = [json.loads(x) for x in lines if x.strip()]
    labels = json.loads(args.labels.read_text())["tasks"]
    adjudication = json.loads(args.adjudication.read_text()) if args.adjudication.exists() else {}
    ruled = adjudication.get("tasks", {})
    try:
        scores = e0.task_scores(rows, labels, ruled)
    except ValueError as exc:
        print(f"graderproof e0-score: {exc}", file=sys.stderr)
        return 1
    pending = [s.task for s in e0.needs_adjudication(scores) if s.task not in ruled]
    if pending:
        print(f"graderproof e0-score: flags awaiting adjudication: {pending}", file=sys.stderr)
        return 1
    result = {
        "schema": "graderproof.e0/1",
        "prereg": args.prereg,
        "labels_path": args.labels.as_posix(),
        "labels_sha256_path": args.labels_sha256.as_posix(),
        "audit_dir": args.audit.as_posix(),
        "bootstrap": {"seed": args.seed, "B": args.replicates, "alpha": 0.05},
        **e0.score(scores, args.seed, args.replicates),
        "tasks": [s.row() for s in scores],
        "provenance": provenance(AuditConfig(seed=args.seed, replicates=args.replicates)),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: result[k] for k in ("recall", "precision", "precision_unadjudicated")}))
    print(f"graderproof e0-score: wrote {args.out}", file=sys.stderr)
    return 0


HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "audit": cmd_audit,
    "repair": cmd_repair,
    "lint": cmd_lint,
    "models": cmd_models,
    "demo": cmd_demo,
    "e0-score": cmd_e0_score,
}


def user_error(exc: Exception) -> str | None:
    """One line for an error the user can act on, or None for an unexpected one."""
    from graderproof.models import CapExceededError, ModelCallBlockedError, ResponseChangedError
    from graderproof.run import InfrastructureError, SandboxPolicyError

    known = (
        CliError,
        InfrastructureError,
        ModelCallBlockedError,
        ResponseChangedError,
        CapExceededError,
    )
    if isinstance(exc, known):
        message = str(exc)
    elif isinstance(exc, SandboxPolicyError):
        message = f"{exc}; use --sandbox bwrap on a host where bubblewrap works"
    elif isinstance(exc, FileNotFoundError):
        name = exc.filename
        message = f"no such file or directory: {name}"
        if name is not None and not Path(name).is_absolute():
            message += (
                " (relative paths start at the current directory: run from the repository "
                "root or pass the path)"
            )
    elif isinstance(exc, OSError | ValueError):
        detail = str(exc)
        if isinstance(exc, OSError) and exc.filename:
            detail = f"{exc.strerror}: {exc.filename}"
        message = f"{detail or type(exc).__name__} (GRADERPROOF_DEBUG=1 shows the traceback)"
    else:
        return None
    return " ".join(message.splitlines())


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit status."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    args.argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return HANDLERS[args.command](args)
    except Exception as exc:
        message = user_error(exc)
        if message is None or os.environ.get("GRADERPROOF_DEBUG") == "1":
            raise
        print(f"graderproof {args.command}: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
