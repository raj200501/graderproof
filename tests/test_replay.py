"""Tests for the offline E0 replay (NC-07): tools/replay_e0_pin.py and tools/replay_compare.py."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import replay_compare as rc
import replay_e0_pin as pin

REPO = Path(__file__).resolve().parent.parent
BANKED = (
    '{\n  "date": "2026-11-03",\n  "total": 1.5,\n  "generated_at": "2026-11-04T02:28:57Z"\n}\n'
)
SALES = "tasks:sales-report"


# ---------------------------------------------------------------- the recorded command


def test_replay_argv_moves_every_output_path() -> None:
    cmd = (
        "/old/.venv/bin/graderproof audit toybench/tasks --sandbox bwrap --store artifacts/x "
        "--ledger=/old/ledger.jsonl --cache /old/cache --out artifacts/e0 --k 3 --seed 2026"
    )
    argv = pin.replay_argv(cmd, Path("/r"), Path("/r/store"), Path("/r/ledger.jsonl"))
    assert argv[:4] == ["audit", "toybench/tasks", "--sandbox", "bwrap"]
    pairs = dict(zip(argv[2::2], argv[3::2], strict=True))
    assert pairs == {
        "--sandbox": "bwrap",
        "--store": "/r/store",
        "--ledger": "/r/ledger.jsonl",
        "--cache": "/r/cache",
        "--out": "/r/out",
        "--k": "3",
        "--seed": "2026",
        "--evidence": "/r/out/evidence",
        "--review-queue": "/r/review_queue",
    }
    with pytest.raises(ValueError, match="not a recorded"):
        pin.replay_argv("graderproof demo", Path("/r"), Path("/s"), Path("/l"))


def test_replay_argv_of_the_banked_e0_command() -> None:
    summary = json.loads((REPO / "artifacts/e0/summary.json").read_text())
    argv = pin.replay_argv(summary["provenance"]["command"], Path("/r"), Path("/s"), Path("/l"))
    assert argv[:2] == ["audit", "toybench/tasks"]
    for flag in ("--confirmatory", "--public-task-ids", "--sandbox", "--prereg", "--seed"):
        assert flag in argv
    assert not [w for w in argv if w.startswith("/home/") or w.startswith("artifacts/")]


# ---------------------------------------------------------------- pinning the clock field


def test_pin_text_swaps_only_the_named_field() -> None:
    replayed = BANKED.replace("2026-11-04T02:28:57Z", "2030-01-01T00:00:00Z")
    assert pin.pin_text(replayed, BANKED, "generated_at") == BANKED
    assert pin.pin_text(BANKED, BANKED, "generated_at") == BANKED
    assert pin.pin_text(replayed.replace("1.5", "2.5"), BANKED, "generated_at") is None
    assert pin.pin_text(replayed.replace("  ", " "), BANKED, "generated_at") is None
    assert pin.pin_text(replayed, BANKED, "date_written") is None
    assert pin.field_value(BANKED, "date") == "2026-11-03"
    assert pin.field_value("{}", "date") is None


def request(purpose: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"purpose": purpose, "items": items}


def item(item_id: str, report: str) -> dict[str, Any]:
    return {"id": item_id, "reference_outcome": {"files": {"report.json": report}, "stdout": ""}}


def store(tmp_path: Path, requests: list[dict[str, Any]]) -> Path:
    root = tmp_path / "store"
    (root / "requests").mkdir(parents=True)
    for i, doc in enumerate(requests):
        (root / "requests" / f"{i:02d}.json").write_text(json.dumps(doc))
    (root / "requests" / "broken.json").write_text("{not json")
    return root


def test_banked_files_finds_one_item_and_refuses_ambiguity(tmp_path: Path) -> None:
    s = store(
        tmp_path,
        [
            request("review", [item("a", "other")]),
            request("requirements", [item("b", "x"), item("a", BANKED)]),
            request("requirements", [item("c", "y"), item("c", "z")]),
        ],
    )
    assert pin.banked_files(s, "a") == {"report.json": BANKED}
    assert pin.banked_files(s, "missing") is None
    assert pin.banked_files(s, "c") is None


class Task:
    def __init__(self, key: str) -> None:
        self.key = key


class Extractor:
    """Stands in for the frozen RequirementExtractor: item(task, reference) -> dict."""

    def item(self, task: Task, reference: str) -> dict[str, Any]:
        h = hashlib.sha256(task.key.encode()).hexdigest()
        return item(h, reference)


def test_install_pins_the_sales_report_item_and_reports_it(tmp_path: Path) -> None:
    h = hashlib.sha256(SALES.encode()).hexdigest()
    s = store(tmp_path, [request("requirements", [item(h, BANKED)])])
    pinner = pin.Pinner(s)
    pin.install(pinner, Extractor)
    now = BANKED.replace("2026-11-04T02:28:57Z", "2030-01-01T00:00:00Z")
    out = Extractor().item(Task(SALES), now)
    assert out["reference_outcome"]["files"]["report.json"] == BANKED
    other = Extractor().item(Task("tasks:other"), now)
    assert other["reference_outcome"]["files"]["report.json"] == now
    assert pinner.report() == [
        "pinned tasks:sales-report report.json generated_at: replayed 2030-01-01T00:00:00Z "
        "served as the banked 2026-11-04T02:28:57Z"
    ]


def test_pinner_refuses_other_differences_and_reports_unreached_tasks(tmp_path: Path) -> None:
    h = hashlib.sha256(SALES.encode()).hexdigest()
    s = store(tmp_path, [request("requirements", [item(h, BANKED)])])
    pinner = pin.Pinner(s)
    changed = item(h, BANKED.replace("1.5", "9.5"))
    assert pinner.pin_item(SALES, changed) == changed
    assert pin.Pinner(tmp_path / "empty", pins={"t:x": {"a": "b"}}).report() == [
        "NOT pinned t:x: task never reached"
    ]
    missing = pin.Pinner(tmp_path / "empty")
    missing.pin_item(SALES, item(h, BANKED))
    assert pinner.report() == [
        "NOT pinned tasks:sales-report report.json generated_at: "
        "the texts differ beyond the generated_at value"
    ]
    assert missing.report() == [
        "NOT pinned tasks:sales-report report.json generated_at: "
        "no single banked requirements item to pin to"
    ]


def test_the_banked_store_pins_the_sales_report_item() -> None:
    """The one clock-dependent item: its banked text differs from a replay only in time."""
    h = hashlib.sha256(SALES.encode()).hexdigest()
    files = pin.banked_files(REPO / "artifacts/model_calls/e0", h)
    assert files is not None
    banked = files["report.json"]
    stamp = pin.field_value(banked, "generated_at")
    assert stamp is not None
    replayed = banked.replace(stamp, "2030-01-01T00:00:00Z")
    assert pin.pin_text(replayed, banked, "generated_at") == banked


def test_replay_script_parses_and_make_runs_it() -> None:
    subprocess.run(["bash", "-n", str(REPO / "tools" / "replay_e0.sh")], check=True)
    assert (REPO / "tools" / "replay_e0.sh").stat().st_mode & 0o111
    text = (REPO / "Makefile").read_text()
    assert "\nreplay-e0: ## " in text and "\ttools/replay_e0.sh\n" in text


# ---------------------------------------------------------------- comparing outputs


def audit(root: Path, variants: list[dict[str, Any]], **summary: Any) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    tasks = [{"task": "tasks:a", "task_hash": "1" * 64, "false_accept": True}]
    (root / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    (root / "variants.jsonl").write_text("".join(json.dumps(v) + "\n" for v in variants))
    doc = {"aggregate": {"n_tasks": 1, "rate": 0.5}, "benchmark": "tasks", **summary}
    (root / "summary.json").write_text(json.dumps(doc))
    return root


def rows() -> list[dict[str, Any]]:
    return [
        {"variant_id": "v1", "kind": "violating", "grader_passed": True, "witness_sha256": "a"},
        {"variant_id": "v2", "kind": "preserving", "grader_passed": True, "witness_sha256": "b"},
    ]


def test_compare_identical_outputs_match(tmp_path: Path) -> None:
    banked = audit(tmp_path / "banked", rows(), provenance={"git_sha": "1"}, paths={"x": "1"})
    replay = audit(tmp_path / "replay", rows(), provenance={"git_sha": "2"}, model_store="/r")
    result = rc.compare(replay, banked)
    assert result["verdict"] == "match"
    assert result["tasks"]["identical_bytes"] is True
    assert result["variants"]["identical"] == 2
    assert rc.lines(result)[-1] == "MATCH"


def test_compare_witness_only_differences_match_unless_strict(tmp_path: Path) -> None:
    changed = rows()
    changed[1]["witness_sha256"] = "c"
    banked, replay = audit(tmp_path / "b", rows()), audit(tmp_path / "r", changed)
    result = rc.compare(replay, banked)
    assert result["verdict"] == "match-except-witness-hashes"
    assert result["variants"]["witness_only_ids"] == ["v2"]
    assert rc.lines(result)[-1] == "MATCH (witness hashes differ in 1 rows)"
    assert rc.compare(replay, banked, strict=True)["verdict"] == "differ"


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda vs, s: vs[0].update(grader_passed=False), "variants.jsonl the same 2"),
        (lambda vs, s: vs.pop(), "DIFFERENT ids (1 missing"),
        (lambda vs, s: vs.append({"variant_id": "v3"}), "DIFFERENT ids (0 missing"),
        (lambda vs, s: s["aggregate"].update(rate=0.25), "summary aggregate DIFFERS in ['rate']"),
        (lambda vs, s: s.update(benchmark="other"), "other summary fields DIFFER: ['benchmark']"),
    ],
)
def test_compare_reports_real_differences(tmp_path: Path, change: Any, where: str) -> None:
    banked = audit(tmp_path / "b", rows())
    vs = rows()
    summary: dict[str, Any] = {"aggregate": {"n_tasks": 1, "rate": 0.5}, "benchmark": "tasks"}
    change(vs, summary)
    replay = audit(tmp_path / "r", vs, **summary)
    result = rc.compare(replay, banked)
    assert result["verdict"] == "differ"
    text = "\n".join(rc.lines(result))
    assert where in text
    assert text.endswith("DIFFER")


def test_compare_reports_changed_task_rows(tmp_path: Path) -> None:
    banked = audit(tmp_path / "b", rows())
    replay = audit(tmp_path / "r", rows())
    (replay / "tasks.jsonl").write_text(json.dumps({"task": "tasks:a", "false_accept": False}))
    result = rc.compare(replay, banked)
    assert result["tasks"]["differing_tasks"] == ["tasks:a"]
    assert result["verdict"] == "differ"
    assert rc.lines(result)[0].startswith("tasks.jsonl DIFFERS")


def test_compare_main_writes_json_and_sets_the_exit_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banked, replay = audit(tmp_path / "b", rows()), audit(tmp_path / "r", rows())
    out = tmp_path / "x" / "replay.json"
    assert rc.main(["--replay", str(replay), "--banked", str(banked), "--json", str(out)]) == 0
    assert json.loads(out.read_text())["verdict"] == "match"
    assert "replay-compare: MATCH" in capsys.readouterr().out
    assert rc.main(["--replay", str(tmp_path / "none"), "--banked", str(banked)]) == 1
    assert "summary.json is missing" in capsys.readouterr().err
    (replay / "variants.jsonl").write_text("")
    assert rc.main(["--replay", str(replay), "--banked", str(banked)]) == 1


def test_banked_record_is_relative_and_carries_provenance(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    banked = root / "artifacts" / "e0"
    replay = root / "runs" / "replay-e0" / "out"
    for d in (banked, replay):
        d.mkdir(parents=True)
    (banked / "summary.json").write_text(json.dumps({"provenance": {"git_sha": "abc123"}}))
    result = {"schema": rc.SCHEMA, "replay_dir": str(replay), "verdict": "match"}
    record = rc.banked_record(result, replay, banked, root, "2026-12-23T00:00:00Z")
    assert record["replay_dir"] == "runs/replay-e0/out"
    assert record["banked_dir"] == "artifacts/e0"
    assert record["verdict"] == "match" and result["replay_dir"] == str(replay)  # not mutated
    prov = record["provenance"]
    assert prov["replayed_commit"] == "abc123" and prov["created_utc"] == "2026-12-23T00:00:00Z"
    assert prov["compared_at_commit"] is None and prov["git_dirty"] is None  # not a git checkout
    assert rc.relative(tmp_path / "elsewhere", root) == str(tmp_path / "elsewhere")


def test_the_banked_replay_record_reproduces_the_frozen_audit() -> None:
    repo = Path(__file__).resolve().parent.parent
    record = json.loads((repo / "artifacts" / "e0" / "replay.json").read_text(encoding="utf-8"))
    summary = json.loads((repo / "artifacts" / "e0" / "summary.json").read_text(encoding="utf-8"))
    assert record["schema"] == rc.SCHEMA and not record["strict"]
    assert record["verdict"] in ("match", "match-except-witness-hashes")
    assert record["tasks"]["identical_bytes"] and record["summary"]["aggregate_identical"]
    assert record["variants"]["other_differences"] == 0
    assert (
        record["variants"]["n_missing_from_replay"] == record["variants"]["n_extra_in_replay"] == 0
    )
    assert record["banked_dir"] == "artifacts/e0" and not record["replay_dir"].startswith("/")
    prov = record["provenance"]
    assert prov["replayed_commit"] == summary["provenance"]["git_sha"]
    assert prov["git_dirty"] is False
