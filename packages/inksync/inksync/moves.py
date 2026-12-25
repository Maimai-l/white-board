"""整块挪过内容之后，按挪之前的版面写的操作落到哪里（docs/protocol.zh-CN.md「整块挪动」）。

文档板插入或删除一页，后面的页连同上面的笔迹一起挪（:meth:`Hub.replace_board`）。断线的设备不知道，它写的坐标
还是挪之前的：直接收下就写到了别的页上。每次挪动在白板信息的 ``moves`` 里记一条::

    {"from": 挪之前的版面, "to": 挪之后的版面, "at": y, "dy": 多少}

中心在 ``at`` 下面的笔画都挪了 ``dy``。版面的名字是随机的，没挪过的是 :data:`START`；epoch 里带着当时的版面，
从那一条起依次算上去就是现在的位置。网页那份实现在 ``web/moves.js``，两边用同一份数据检查
（``tests/fixtures/moves.json``）。
"""

from __future__ import annotations

import re
import secrets
from typing import Any, Dict, List, Mapping, Optional, Tuple

START = "0"
MAX_MOVES = 40

_NAME_RE = re.compile(r"^[0-9a-f]{1,16}$")
Move = Dict[str, Any]


def _number(value: Any) -> bool:
    # 不用 models.is_number：models 要用这个模块。NaN 和自己不相等，无穷大减自己也不是 0
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value - value == 0


def _name(value: Any) -> bool:
    return isinstance(value, str) and bool(_NAME_RE.match(value))


def sanitize_moves(raw: Any) -> List[Move]:
    """文件里的 ``moves``。前后接不上就整份不要：不知道挪了多少时，照原来的坐标收下。"""
    if not isinstance(raw, list) or len(raw) > MAX_MOVES:
        return []
    out: List[Move] = []
    for item in raw:
        if not isinstance(item, dict) or not (_name(item.get("from")) and _name(item.get("to"))):
            return []
        if not (_number(item.get("at")) and _number(item.get("dy"))):
            return []
        if out and out[-1]["to"] != item["from"]:
            return []
        out.append({key: item[key] for key in ("from", "to", "at", "dy")})
    return out


def layout_of(meta: Mapping[str, Any]) -> str:
    """这块白板现在的版面。"""
    known = meta.get("moves")
    return known[-1]["to"] if known else START


def layout_in(epoch: Any) -> str:
    """签发这个 epoch 时的版面，写在第四段；没有第四段的那时还没有挪过。"""
    parts = epoch.partition("-")[0].split(".") if isinstance(epoch, str) else []
    return parts[3] if len(parts) > 3 else START


def record(meta: Mapping[str, Any], at: float, dy: float) -> List[Move]:
    """``meta`` 的 ``moves`` 再加一条。太早的去掉：那时断线、现在才连上的，照原来的坐标收下。"""
    move = {"from": layout_of(meta), "to": secrets.token_hex(4), "at": at, "dy": dy}
    return [*(meta.get("moves") or []), move][-MAX_MOVES:]


def since(meta: Mapping[str, Any], layout: str) -> List[Move]:
    """从 ``layout`` 到现在挪过的几次；没挪过、不认识的版面返回空的。"""
    known = meta.get("moves") or []
    for i in range(len(known) - 1, -1, -1):
        if known[i]["from"] == layout:
            return known[i:]
    return []


def _forward(center: float, moves: List[Move]) -> float:
    """中心原来在 ``center`` 的一共挪了多少。"""
    total = 0.0
    for move in moves:
        if center > move["at"]:
            center += move["dy"]
            total += move["dy"]
    return total


def _backward(center: float, moves: List[Move]) -> float:
    """中心现在在 ``center`` 的一共挪了多少。"""
    total = 0.0
    for move in reversed(moves):
        if center > move["at"] + move["dy"]:
            center -= move["dy"]
            total += move["dy"]
    return total


def _span(values: List[Any]) -> Optional[Tuple[float, float]]:
    return (min(values), max(values)) if values and all(_number(value) for value in values) else None


def _center(stroke: Any) -> Optional[float]:
    """和文档板分页用的一样：外框的中间。读不懂的返回 None，留给后面的校验拒掉。"""
    points = stroke.get("p") if isinstance(stroke, dict) else None
    span = _span(points[1::3]) if isinstance(points, list) else None
    return None if span is None else (span[0] + span[1]) / 2


def _shift_mask(chains: List[List[Any]], dy: float) -> List[List[Any]]:
    return [[v + dy if i and i % 2 == 0 else v for i, v in enumerate(chain)] for chain in chains]


def _mask_rows(chains: Any) -> Optional[List[Any]]:
    if not isinstance(chains, list) or not all(isinstance(chain, list) for chain in chains):
        return None
    return [value for chain in chains for value in chain[2::2]]


def is_mask(chains: Any) -> bool:
    """能跟着挪的遮罩。不认识的内容（kinds.py）的 ``m`` 不一定是遮罩，不像的不动。"""
    rows = _mask_rows(chains)
    return bool(rows) and _span(rows) is not None


def _shift(stroke: Any, dy: float) -> Any:
    if not dy:
        return stroke
    out = {**stroke, "p": [v + dy if i % 3 == 1 else v for i, v in enumerate(stroke["p"])]}
    if is_mask(stroke.get("m")):
        out["m"] = _shift_mask(stroke["m"], dy)
    return out


def _mask_distance(rows: Tuple[float, float], dy: float, span: Tuple[float, float]) -> float:
    middle = (rows[0] + rows[1]) / 2 + dy
    return max(span[0] - middle, middle - span[1], 0.0)


def _carry_mask(item: Any, moves: List[Move], strokes: Mapping[str, Any]) -> Any:
    """遮罩跟着它那一笔走。那一笔已经挪过了，挪了多少从它现在的位置倒推；倒推不准（写在删掉的那页上、后来才收下的）
    时擦痕会离开那一笔，这时按擦痕自己的位置算。"""
    chains = item.get("m") if isinstance(item, dict) else None
    rows = _span(_mask_rows(chains) or [])
    if rows is None:
        return item
    dy = _forward((rows[0] + rows[1]) / 2, moves)
    key = item.get("id")
    stroke = strokes.get(key) if isinstance(key, str) else None
    center = _center(stroke)
    if center is not None:
        span = _span(stroke["p"][1::3])
        back = _backward(center, moves)
        if _mask_distance(rows, back, span) <= _mask_distance(rows, dy, span):
            dy = back
    return {**item, "m": _shift_mask(chains, dy)} if dy else item


def carry(raw: Any, base: Any, moves: List[Move], strokes: Mapping[str, Any]) -> Tuple[Any, Any]:
    """按旧版面写的一个操作（和它的 ``base``）换到现在的版面上，不改传进来的。``strokes``：现在白板上的笔画。"""
    if not moves or not isinstance(raw, dict):
        return raw, base
    shifts: Dict[str, float] = {}
    if isinstance(base, dict):
        moved = {}
        for key, box in base.items():
            center = _center(box)
            shifts[key] = 0.0 if center is None else _forward(center, moves)
            moved[key] = _shift(box, shifts[key])
    else:
        moved = base

    def one(stroke: Any) -> Any:
        center = _center(stroke)
        if center is None:
            return stroke
        key = stroke.get("id")
        before = base.get(key) if isinstance(key, str) and key in shifts else None
        if before is not None and _center(before) is not None and before["p"][:2] == stroke["p"][:2]:
            return _shift(stroke, shifts[key])  # 只改了字：框变高了中心也跟着下移，还算原来那一页的
        return _shift(stroke, _forward(center, moves))

    if raw.get("op") in ("add", "restore", "update") and isinstance(raw.get("strokes"), list):
        raw = {**raw, "strokes": [one(stroke) for stroke in raw["strokes"]]}
    elif raw.get("op") == "mask" and isinstance(raw.get("masks"), list):
        raw = {**raw, "masks": [_carry_mask(item, moves, strokes) for item in raw["masks"]]}
    return raw, moved
