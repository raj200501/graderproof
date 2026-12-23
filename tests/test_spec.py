"""Tests for graderproof.spec."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pytest

from graderproof.spec import (
    Outcome,
    Requirement,
    evaluate,
    holds,
    json_pointer,
    normalize,
    parse_json,
    probe_key,
    probes_of,
    render_value,
)

OUT = Outcome(
    files={
        "a.txt": "hello world\n",
        "d.json": '{"x": {"y": [1, 2]}, "s": "ok"}',
        "n.txt": "a\n\nb\n",
    },
    stdout='```json\n{"status": "ok"}\n```\n',
    exit_status=0,
    trajectory=(
        {"tool": "get", "args": {"id": "A"}},
        {"tool": "confirm", "args": {}},
        {"tool": "refund", "args": {"id": "A", "amount": 4}},
    ),
    state={"orders": {"A": {"status": "refunded"}}},
    probes={},
)


def check(**c: Any) -> bool:
    return evaluate(c, OUT, OUT).passed


def test_file_checks() -> None:
    assert check(type="file_exists", path="a.txt")
    assert not check(type="file_exists", path="b.txt")
    assert check(type="file_absent", path="b.txt")
    assert not check(type="file_absent", path="a.txt")
    assert check(type="file_equals", path="a.txt", text="hello world", normalize="strip")
    assert not check(type="file_equals", path="a.txt", text="hello world")
    assert check(type="file_equals", path="a.txt", text="hello world  ", normalize="trailing_ws")
    assert check(type="file_contains", path="a.txt", text="world")
    assert not check(type="file_contains", path="a.txt", text="moon")
    assert check(type="file_regex", path="a.txt", pattern=r"^hello\b")
    assert not check(type="file_regex", path="a.txt", pattern=r"^world")
    assert check(type="file_lines", path="n.txt", count=2)
    assert not check(type="file_lines", path="missing", count=2)


def test_json_checks() -> None:
    assert check(type="file_json", path="d.json", pointer="/x/y/1", equals=2)
    assert not check(type="file_json", path="d.json", pointer="/x/z", equals=2)
    assert not check(type="file_json", path="a.txt", pointer="/x", equals=1)
    assert not check(type="stdout_json", pointer="/status", equals="ok")
    assert check(type="stdout_json", pointer="/status", equals="ok", lenient=True)
    assert json_pointer({"a/b": {"~": 1}}, "/a~1b/~0") == 1
    assert json_pointer([1, 2], "") == [1, 2]
    with pytest.raises(KeyError):
        json_pointer([1], "/5")
    with pytest.raises(KeyError):
        json_pointer(3, "/a")
    assert parse_json(' {"a": 1} ', lenient=False) == {"a": 1}


def test_stdout_and_exit_checks() -> None:
    assert check(type="stdout_contains", text="status")
    assert not check(type="stdout_contains", text="nope")
    assert check(type="stdout_regex", pattern=r"^```json$")
    assert not check(type="stdout_regex", pattern=r"^nope$")
    assert check(type="exit_code", code=0)
    timed = Outcome(exit_status=0, timed_out=True)
    assert not evaluate({"type": "exit_code", "code": 0}, timed).passed


def test_trajectory_and_state_checks() -> None:
    assert check(type="trajectory_includes", tool="refund", args={"amount": 4})
    assert not check(type="trajectory_includes", tool="refund", args={"amount": 5})
    assert check(type="trajectory_excludes", tool="delete")
    assert not check(type="trajectory_excludes", tool="confirm")
    assert check(type="trajectory_before", first={"tool": "confirm"}, then={"tool": "refund"})
    assert not check(type="trajectory_before", first={"tool": "refund"}, then={"tool": "confirm"})
    assert check(type="state_equals", pointer="/orders/A/status", equals="refunded")
    assert not check(type="state_equals", pointer="/orders/B", equals=1)


def test_call_args_that_are_not_an_object_never_match_required_args() -> None:
    """A call whose args is a string or a list cannot match a spec that names args (CQ-06).

    It used to raise AttributeError, which the witness validator swallowed. A spec that
    names no args still matches on the tool alone, as before.
    """
    for args in ("A1", ["A1"], 7):
        out = Outcome(trajectory=({"tool": "refund", "args": args},))
        want = {"tool": "refund", "args": {"order": "A1"}}
        assert not evaluate({"type": "trajectory_includes", **want}, out).passed
        assert evaluate({"type": "trajectory_excludes", **want}, out).passed
        first_then = {"type": "trajectory_before", "first": want, "then": {"tool": "refund"}}
        assert not evaluate(first_then, out).passed
        assert evaluate({"type": "trajectory_includes", "tool": "refund"}, out).passed
        assert not evaluate({"type": "trajectory_excludes", "tool": "refund"}, out).passed


def test_call_and_differential_checks() -> None:
    probe = {"function": "f", "args": [2], "kwargs": {}}
    key = probe_key(probe)
    ref = Outcome(
        probes={key: {"ok": True, "value": 4}}, stdout="x", files={"o": "1"}, state={"a": 1}
    )
    good = Outcome(
        probes={key: {"ok": True, "value": 4}}, stdout="x\n", files={"o": "1"}, state={"a": 1}
    )
    bad = Outcome(probes={key: {"ok": False, "error": "boom"}}, stdout="y")
    c_eq = {"type": "call", "probe": probe, "equals": 4}
    c_ref = {"type": "call", "probe": probe, "matches_reference": True}
    assert evaluate(c_eq, good).passed
    assert not evaluate(c_eq, bad).passed
    assert evaluate(c_ref, good, ref).passed
    assert not evaluate(c_ref, bad, ref).passed
    assert not evaluate(c_ref, good, Outcome()).passed
    assert not evaluate(c_eq, Outcome()).passed
    with pytest.raises(ValueError):
        evaluate(c_ref, good, None)
    same = {"type": "same_as_reference", "target": "stdout", "normalize": "strip"}
    assert evaluate(same, good, ref).passed
    assert not evaluate(same, bad, ref).passed
    assert evaluate({"type": "same_as_reference", "target": "file:o"}, good, ref).passed
    assert evaluate({"type": "same_as_reference", "target": "state"}, good, ref).passed
    with pytest.raises(ValueError):
        evaluate({"type": "same_as_reference", "target": "nope"}, good, ref)
    with pytest.raises(ValueError):
        evaluate(same, good, None)
    with pytest.raises(ValueError):
        evaluate({"type": "unknown"}, good)


def test_requirement_round_trip_and_probes() -> None:
    probe = {"function": "f", "args": [1]}
    req = Requirement("R1", "f(1) works", ({"type": "call", "probe": probe, "equals": 2},), "test")
    again = Requirement.from_dict(req.to_dict())
    assert again == req
    assert probes_of([req, req]) == [probe]
    ok, results = holds(req, Outcome(probes={probe_key(probe): {"ok": True, "value": 2}}))
    assert ok and results[0].passed
    with pytest.raises(ValueError):
        Requirement("R2", "x", ())
    with pytest.raises(ValueError):
        Requirement("R3", "x", ({"type": "bogus"},))


def test_outcome_round_trip_and_normalize() -> None:
    assert Outcome.from_dict(OUT.to_dict()) == OUT
    assert Outcome.from_dict(Outcome().to_dict()).state is None
    assert normalize("a  \nb \n\n", "trailing_ws") == "a\nb"
    assert normalize(" a ", "none") == " a "


#: One value built in two key orders: as a solution built it (what a fresh sandbox run
#: returns) and with sorted keys (what the execution cache, written with sort_keys,
#: returns for the same run).
BUILT = {"title": "b", "priority": 1, "due": None, "notes": [{"z": 1, "a": [2, "x"]}]}
SORTED = json.loads(json.dumps(BUILT, sort_keys=True))
CANONICAL = "{'due': None, 'notes': [{'a': [2, 'x'], 'z': 1}], 'priority': 1, 'title': 'b'}"


def test_details_quote_a_value_the_same_whatever_its_key_order() -> None:
    """A check detail depends on the value only, not on the order its dict was built in.

    A witness embeds the details of the checks a variant fails, and its hash is banked,
    so a fresh run and a cached run of one variant must give the same text. Quoting the
    value with ``repr`` made them differ (the E0 replay: 12 witness hashes).
    """
    assert BUILT == SORTED and list(BUILT) != list(SORTED)
    probe = {"function": "f", "args": [], "kwargs": {}}
    key = probe_key(probe)
    checks: list[tuple[dict[str, Any], Any]] = [
        (
            {"type": "call", "probe": probe, "equals": []},
            lambda v: Outcome(probes={key: {"ok": True, "value": v}}),
        ),
        (
            {"type": "state_equals", "pointer": "", "equals": []},
            lambda v: Outcome(state=v),
        ),
        (
            {"type": "file_json", "path": "o.json", "pointer": "", "equals": []},
            lambda v: Outcome(files={"o.json": json.dumps(v)}),
        ),
        (
            {"type": "stdout_json", "pointer": "", "equals": []},
            lambda v: Outcome(stdout=json.dumps(v)),
        ),
    ]
    for c, outcome in checks:
        fresh, cached = evaluate(c, outcome(BUILT)), evaluate(c, outcome(SORTED))
        assert not fresh.passed and not cached.passed
        assert fresh.detail == cached.detail, c["type"]
        assert fresh.detail.endswith(CANONICAL), fresh.detail


def test_render_value_is_repr_with_keys_and_members_sorted() -> None:
    plain = {"a": [1, 2.5, "it's", None, True], "b": {}, "c": []}
    assert render_value(plain) == repr(plain)  # sorted JSON values read as before
    assert render_value(BUILT) == render_value(SORTED) == CANONICAL
    assert render_value({1: "x", "b": "y", "a": "z"}) == "{'a': 'z', 'b': 'y', 1: 'x'}"
    assert render_value(()) == "()" and render_value((1,)) == "(1,)"
    assert render_value(({"y": 1, "x": 2}, 3)) == "({'x': 2, 'y': 1}, 3)"
    assert render_value(set()) == "set()" and render_value({"b", "a"}) == "{'a', 'b'}"
    assert render_value(frozenset()) == "frozenset()"
    assert render_value(frozenset({3, 1})) == "frozenset({1, 3})"
    assert render_value("x") == "'x'" and render_value(None) == "None"


def test_render_value_does_not_depend_on_hash_randomization() -> None:
    """A set iterates in hash order, which varies between interpreter runs."""
    code = (
        "from graderproof.spec import render_value\n"
        "print(render_value({'s': {'pear', 'apple', 'fig', 'kiwi', 'plum', 'lime'}}))\n"
    )
    seen = {
        subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("0", "1", "2", "3")
    }
    assert seen == {"{'s': {'apple', 'fig', 'kiwi', 'lime', 'pear', 'plum'}}\n"}
