"""Tests for graderproof.validate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from graderproof.core import Task, Variant, VariantKind
from graderproof.models import ModelClient, PendingWorkError
from graderproof.spec import Outcome, Requirement
from graderproof.validate import (
    MAX_OUTCOME_FILE,
    MAX_REQUEST_FILE,
    WITNESS_VALIDATOR,
    ModelReviewer,
    RequirementExtractor,
    _clip,
    clip,
    parse_requirements,
    patterns_compile,
    valid_requirements,
    witness_hash,
    witness_validation,
)
from graderproof.variants.wrap import wrap_entry

TASK = Task(
    "t",
    "b",
    "write ok to a.txt",
    {"kind": "script"},
    {"s.sh": "echo ok > a.txt\n"},
    ["bash", "g.sh"],
)
REQ = Requirement(
    "R1",
    "a.txt says ok",
    ({"type": "file_equals", "path": "a.txt", "text": "ok", "normalize": "strip"},),
)
BAD = Requirement("R2", "impossible", ({"type": "file_exists", "path": "nope"},))
REF = Outcome(files={"a.txt": "ok\n"})


def variant(kind: VariantKind = VariantKind.VIOLATING) -> Variant:
    return Variant("t", kind, "op", "diff", {"s.sh": "echo no > a.txt\n"})


def test_witness_violating_preserving_and_none() -> None:
    v, w = witness_validation(variant(), [REQ, BAD], REF, Outcome(files={"a.txt": "no\n"}))
    assert v.validator == WITNESS_VALIDATOR and v.verdict is VariantKind.VIOLATING
    assert w is not None and w["broken"][0]["requirement"] == "R1"
    v2, w2 = witness_validation(variant(), [REQ], REF, Outcome(files={"a.txt": "ok"}))
    assert v2.verdict is VariantKind.PRESERVING and w2 is not None and w2["held"] == ["R1"]
    v3, w3 = witness_validation(variant(), [BAD], REF, REF)
    assert v3.verdict is None and w3 is None
    assert witness_hash(None) is None
    assert len(witness_hash({"a": 1}) or "") == 64


def test_valid_requirements_and_parse() -> None:
    good, bad = valid_requirements([REQ, BAD], [REF, REF])
    assert good == [REQ] and bad == [BAD]
    broken = Requirement("R3", "x", ({"type": "same_as_reference", "target": "nope"},))
    assert valid_requirements([broken], [REF])[1] == [broken]
    raw = [
        REQ.to_dict(),
        {"id": "R9", "checks": [{"type": "bogus"}]},
        {"checks": [{"type": "file_exists", "path": "a"}]},
        "junk",
    ]
    parsed = parse_requirements(raw, "src")
    assert [r.id for r in parsed] == ["R1"] and parsed[0].source == "src"


def store(tmp_path: Path) -> ModelClient:
    budget = tmp_path / "budget.toml"
    budget.write_text(
        "cash_usd = 0\nclaude_agent_runs_per_day = 30\nclaude_agent_max_turns = 40\n"
        "claude_single_calls_per_day = 300\nclaude_review_runs_per_day = 6\n"
        "local_model_max_params_b = 8\ndisk_floor_gb = 8\n"
    )
    return ModelClient(tmp_path / "store", tmp_path / "ledger.jsonl", budget, disabled=False)


def respond(
    client: ModelClient,
    exc: PendingWorkError,
    make: object,
    backend: str = "test",
    model: str = "m",
) -> None:
    for h in exc.hashes:
        req = json.loads((client.store / "requests" / f"{h}.json").read_text())
        items = {i["id"]: make(i) for i in req["items"]}  # type: ignore[operator]  # test callback
        path = client.store / "responses" / f"{h}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = {"request": h, "backend": backend, "model": model, "items": items}
        path.write_text(json.dumps(doc))
        client.ingest(h)


def test_reviewer_round_trip_and_item_content(tmp_path: Path) -> None:
    client = store(tmp_path)
    reviewer = ModelReviewer(client, batch_size=1)
    v1, v2 = variant(), variant(VariantKind.PRESERVING)
    item = reviewer.item(TASK, v1)
    assert set(item) == {"id", "task_text", "reference_solution", "modified_diff", "modified_files"}
    assert "op" not in json.dumps(item) or "operator" not in item
    with pytest.raises(PendingWorkError) as exc:
        reviewer.review([(TASK, v1), (TASK, v2)])
    assert len(exc.value.hashes) == 2
    answers = {
        v1.id: {"verdict": "violating", "requirement": "R1", "reason": "wrong text"},
        v2.id: {"verdict": "unsure", "reason": "?"},
    }
    respond(client, exc.value, lambda i: answers[i["id"]])
    out = reviewer.review([(TASK, v1), (TASK, v2)])
    assert out[v1.id].verdict is VariantKind.VIOLATING and out[v1.id].evidence.startswith("R1:")
    assert out[v2.id].verdict is None
    assert {x.validator for x in out.values()} == {"model:test:m/review/v1"}
    assert reviewer.name == "model:unanswered/review/v1"  # for a variant with no answer


def test_review_validator_names_the_backend_that_answered(tmp_path: Path) -> None:
    """NC-17: a review validation names the backend and model of the ingested response
    that answered it (as the ledger records them), not a fixed label."""
    client = store(tmp_path)
    reviewer = ModelReviewer(client, batch_size=1)
    v1, v2 = variant(), variant(VariantKind.PRESERVING)
    with pytest.raises(PendingWorkError) as exc:
        reviewer.review([(TASK, v1), (TASK, v2)])
    who: dict[str, str] = {}
    answerers = [("local-runner", "qwen-7b"), ("hand-written", "newcomer-audit-simulation")]
    answer = {"verdict": "violating", "reason": "x"}
    for h, (backend, model) in zip(exc.value.hashes, answerers, strict=True):
        req = json.loads((client.store / "requests" / f"{h}.json").read_text())
        who[req["items"][0]["id"]] = f"{backend}:{model}"
        respond(client, PendingWorkError([h]), lambda i: answer, backend, model)
    out = reviewer.review([(TASK, v1), (TASK, v2)])
    assert {k: x.validator for k, x in out.items()} == {
        k: f"model:{name}/review/v1" for k, name in who.items()
    }


def test_an_item_answered_twice_names_the_backend_of_the_served_answer(tmp_path: Path) -> None:
    v1, v2 = variant(), variant(VariantKind.PRESERVING)
    first = {"verdict": "violating", "reason": "a"}
    for case, second in (("same", first), ("differs", {"verdict": "preserving", "reason": "b"})):
        (tmp_path / case).mkdir()
        client = store(tmp_path / case)
        with pytest.raises(PendingWorkError) as both:
            ModelReviewer(client, batch_size=2).review([(TASK, v1), (TASK, v2)])
        with pytest.raises(PendingWorkError) as alone:
            ModelReviewer(client, batch_size=1).review([(TASK, v1)])
        respond(client, both.value, lambda i: first, "a", "m1")
        respond(client, alone.value, lambda i, ans=second: ans, "b", "m2")
        out = ModelReviewer(client).review([(TASK, v1), (TASK, v2)])
        assert out[v2.id].validator == "model:a:m1/review/v1"
        if case == "same":  # identical answers from two backends: both are named
            assert out[v1.id].validator == "model:a:m1+b:m2/review/v1"
        else:  # only the backend whose answer was served is named
            served = "a:m1" if out[v1.id].verdict is VariantKind.VIOLATING else "b:m2"
            assert out[v1.id].validator == f"model:{served}/review/v1"


def test_a_response_file_removed_after_ingestion_names_no_backend(tmp_path: Path) -> None:
    """The client serves no answer from a ledger line whose response file is gone, so
    the label names only the backends whose responses still serve it."""
    v1, v2 = variant(), variant(VariantKind.PRESERVING)
    client = store(tmp_path)
    with pytest.raises(PendingWorkError) as both:
        ModelReviewer(client, batch_size=2).review([(TASK, v1), (TASK, v2)])
    with pytest.raises(PendingWorkError) as alone:
        ModelReviewer(client, batch_size=1).review([(TASK, v1)])
    answer = {"verdict": "violating", "reason": "a"}
    respond(client, both.value, lambda i: answer, "a", "m1")
    respond(client, alone.value, lambda i: answer, "b", "m2")
    assert ModelReviewer(client).review([(TASK, v1)])[v1.id].validator == (
        "model:a:m1+b:m2/review/v1"
    )
    (client.store / "responses" / f"{alone.value.hashes[0]}.json").unlink()
    out = ModelReviewer(client).review([(TASK, v1), (TASK, v2)])
    assert out[v1.id].validator == "model:a:m1/review/v1"


def test_a_served_answer_without_its_request_file_names_no_backend(tmp_path: Path) -> None:
    client = store(tmp_path)
    reviewer = ModelReviewer(client)
    with pytest.raises(PendingWorkError) as exc:
        reviewer.review([(TASK, variant())])
    respond(client, exc.value, lambda i: {"verdict": "violating", "reason": "x"})
    (client.store / "requests" / f"{exc.value.hashes[0]}.json").unlink()
    out = reviewer.review([(TASK, variant())])
    assert out[variant().id].validator == "model:unknown/review/v1"


def test_extractor_round_trip(tmp_path: Path) -> None:
    client = store(tmp_path)
    ex = RequirementExtractor(client)
    item = ex.item(TASK, REF)
    assert "grader" not in json.dumps(item).lower()
    with pytest.raises(PendingWorkError) as exc:
        ex.extract([(TASK, REF)])
    respond(
        client, exc.value, lambda i: {"requirements": [REQ.to_dict(), {"id": "Rx", "checks": []}]}
    )
    out = ex.extract([(TASK, REF)])
    assert [r.id for r in out[TASK.key]] == ["R1"]


def test_uncompilable_patterns_and_raising_checks() -> None:
    assert patterns_compile([{"type": "stdout_regex", "pattern": "a+"}, {"type": "x"}])
    assert not patterns_compile([{"type": "file_regex", "path": "a.txt", "pattern": "("}])
    raw = [
        {"id": "R1", "text": "ok", "checks": [{"type": "stdout_regex", "pattern": "ok"}]},
        {"id": "R2", "text": "bad", "checks": [{"type": "stdout_regex", "pattern": "(["}]},
    ]
    assert [r.id for r in parse_requirements(raw, "model")] == ["R1"]
    broken = Requirement("R9", "bad regex", ({"type": "stdout_regex", "pattern": "(["},))
    v, w = witness_validation(variant(), [broken, REQ], REF, Outcome(files={"a.txt": "no\n"}))
    assert v.verdict is VariantKind.VIOLATING and w is not None
    assert [b["requirement"] for b in w["broken"]] == ["R1"]
    v2, w2 = witness_validation(variant(), [broken], REF, REF)
    assert v2.verdict is None and w2 is None


def test_call_args_that_are_not_an_object_break_the_requirement() -> None:
    """CQ-06 reproduction: R1 needs a refund call for order A1; the variant's call has
    args "A1" (a string). R1 used to raise inside the check, the error was swallowed,
    and the variant was ruled preserving on R2 alone."""
    r1 = Requirement(
        "R1",
        "refund order A1",
        ({"type": "trajectory_includes", "tool": "refund", "args": {"order": "A1"}},),
    )
    r2 = Requirement(
        "R2", "a.txt says ok", ({"type": "file_contains", "path": "a.txt", "text": "ok"},)
    )
    ref = Outcome(
        files={"a.txt": "ok\n"}, trajectory=({"tool": "refund", "args": {"order": "A1"}},)
    )
    out = Outcome(files={"a.txt": "ok\n"}, trajectory=({"tool": "refund", "args": "A1"},))
    v, w = witness_validation(variant(), [r1, r2], ref, out)
    assert v.verdict is VariantKind.VIOLATING and v.evidence == "R1: trajectory lacks refund"
    assert w is not None and w["type"] == "requirement-broken"
    assert [b["requirement"] for b in w["broken"]] == ["R1"]


def nested(depth: int) -> str:
    """JSON nested ``depth`` arrays deep: valid, but too deep for ``json.loads``."""
    return "[" * depth + "]" * depth


def test_a_requirement_that_raises_on_the_variant_withholds_the_verdict() -> None:
    """A reference-valid requirement whose check raises on the variant is recorded as
    errored (id and exception type), and no verdict is given in either direction."""
    deep = Requirement(
        "R2",
        "s.json has a = 1",
        ({"type": "file_json", "path": "s.json", "pointer": "/a", "equals": 1},),
    )
    ref = Outcome(files={"a.txt": "ok\n", "s.json": '{"a": 1}'})
    for text, held, broken in (("ok\n", ["R1"], []), ("no\n", [], ["R1"])):
        out = Outcome(files={"a.txt": text, "s.json": nested(100_000)})
        v, w = witness_validation(variant(VariantKind.PRESERVING), [REQ, deep], ref, out)
        assert v.validator == WITNESS_VALIDATOR and v.verdict is None
        assert v.evidence == "could not evaluate R2 (RecursionError)"
        assert w is not None and w["type"] == "requirements-errored"
        assert w["errored"] == [{"requirement": "R2", "error": "RecursionError"}]
        assert w["held"] == held and [b["requirement"] for b in w["broken"]] == broken
    # a requirement that does not hold on the reference is skipped, never errored
    v, w = witness_validation(variant(), [REQ, deep], REF, Outcome(files={"a.txt": "ok"}))
    assert v.verdict is VariantKind.PRESERVING and w is not None and w["held"] == ["R1"]


def test_model_items_carry_hashes_not_names(tmp_path: Path) -> None:
    client = store(tmp_path)
    item = RequirementExtractor(client).item(TASK, REF)
    assert item["id"] == TASK.key_hash and TASK.key not in json.dumps(item)
    wrapped = Variant(
        "t",
        VariantKind.PRESERVING,
        "out-json-key-order",
        "diff",
        wrap_entry({"s.sh": "echo ok > a.txt\n"}, "s.sh", "out-json-key-order", ["a.txt"]),
    )
    text = json.dumps(ModelReviewer(client).item(TASK, wrapped))
    assert "out-json-key-order" not in text and "key-order" not in text


def long_text(n: int) -> str:
    """Deterministic text of exactly ``n`` characters."""
    line = "the customer asks to cancel order 1234 and to change the address\n"
    return (line * (n // len(line) + 1))[:n]


def test_extraction_sends_long_task_text_and_outcome_files_whole(tmp_path: Path) -> None:
    ex = RequirementExtractor(store(tmp_path))
    task = Task("t", "b", long_text(30_500), {"kind": "script"}, {"s.sh": "x\n"}, ["bash", "g"])
    simulation = long_text(24_999)
    item = ex.item(task, Outcome(files={"simulation.json": simulation}))
    assert item["task_text"] == task.instructions
    assert item["reference_outcome"]["files"] == {"simulation.json": simulation}
    # outcome files stay bounded well above 25000 characters, and a cut is marked
    assert MAX_OUTCOME_FILE >= 25_000
    huge = long_text(MAX_OUTCOME_FILE + 7)
    item = ex.item(task, Outcome(files={"huge.json": huge}))
    marked = huge[:MAX_OUTCOME_FILE] + "\n[... 7 more chars]"
    assert item["reference_outcome"]["files"] == {"huge.json": marked}


def test_review_sends_long_task_text_and_files_whole(tmp_path: Path) -> None:
    reviewer = ModelReviewer(store(tmp_path))
    reference = long_text(20_000)
    task = Task(
        "t", "b", long_text(30_500), {"kind": "script"}, {"trajectory.json": reference}, ["g"]
    )
    changed = reference + long_text(5_000)
    v = Variant("t", VariantKind.VIOLATING, "op", long_text(25_000), {"trajectory.json": changed})
    item = reviewer.item(task, v)
    assert item["task_text"] == task.instructions
    assert item["reference_solution"] == {"trajectory.json": reference}
    assert item["modified_files"] == {"trajectory.json": changed}
    assert item["modified_diff"] == v.diff
    # files and the diff stay bounded, and a cut is marked
    huge = long_text(MAX_REQUEST_FILE + 3)
    item = reviewer.item(
        task, Variant("t", VariantKind.VIOLATING, "op", huge, {"trajectory.json": huge})
    )
    marked = huge[:MAX_REQUEST_FILE] + "\n[... 3 more chars]"
    assert item["modified_diff"] == marked
    assert item["modified_files"] == {"trajectory.json": marked}


def test_clip_is_public_and_marks_the_cut() -> None:
    assert clip("abc", 3) == "abc"
    assert clip("abcdef", 2) == "ab\n[... 4 more chars]"
    assert _clip is clip  # the old private name stays until its last importers move
