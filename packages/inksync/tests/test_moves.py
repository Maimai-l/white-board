"""整块挪过内容之后，按旧版面写的操作落到哪里（inksync.moves）。两台设备的样子在 tests/fault/test_pages_moved_offline.py。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inksync import models, moves

CASES = json.loads((Path(__file__).parent / "fixtures" / "moves.json").read_text("utf-8"))
MOVE = {"from": "0", "to": "aa", "at": 812.0, "dy": 824.0}


def test_same_as_the_page():
    """网页那份（tests/js/moves.test.mjs）用同一份数据：两边算的一个数不差。"""
    for case in CASES:
        before = json.dumps(case, ensure_ascii=False)
        now = {stroke["id"]: stroke for stroke in case["now"]}
        op, base = moves.carry(case["op"], case["base"], case["moves"], now)
        assert {"op": op, "base": base} == case["want"]
        assert json.dumps(case, ensure_ascii=False) == before  # 传进来的没有动


@pytest.mark.parametrize(
    "raw",
    [
        "不是操作",
        {"op": "add"},
        {"op": "add", "strokes": [None, {}, {"p": "x"}, {"p": [1]}, {"p": [0, float("nan"), 0]}, {"p": [0, "y", 0]}]},
        {"op": "mask", "masks": [None, {}, {"id": 3, "m": [[1, 2, 3]]}, {"id": "a", "m": [None]}, {"id": "a", "m": 5}]},
    ],
)
def test_nonsense_is_left_for_the_check_that_refuses_it(raw):
    op, base = moves.carry(raw, {"a": None, "b": {"p": []}}, [MOVE], {})
    assert type(op) is type(raw) and base == {"a": None, "b": {"p": []}}


def test_moves_in_a_file():
    meta = models.sanitize_meta({"id": "b", "moves": [MOVE, {**MOVE, "from": "aa", "to": "bb", "extra": 1}]})
    assert [move["to"] for move in meta["moves"]] == ["aa", "bb"] and "extra" not in meta["moves"][1]
    assert moves.layout_of(meta) == "bb"
    assert "moves" not in models.sanitize_meta({"id": "b"})
    for bad in (
        "x",
        [None],
        [MOVE, MOVE],
        [{**MOVE, "dy": float("inf")}],
        [{**MOVE, "to": "a.b"}],
        [{**MOVE, "at": "1"}],
    ):
        assert "moves" not in models.sanitize_meta({"id": "b", "moves": bad})


def test_only_the_latest_moves_are_kept():
    meta = {}
    for _ in range(moves.MAX_MOVES + 5):
        meta = {"moves": moves.record(meta, 0.0, 10.0)}
    assert len(moves.sanitize_moves(meta["moves"])) == moves.MAX_MOVES
    assert moves.since(meta, moves.START) == []  # 太久以前的，不知道挪了多少
    assert len(moves.since(meta, meta["moves"][-1]["from"])) == 1
