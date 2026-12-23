"""断线时改的文字框，连上之后怎么算（docs/protocol.md「断线时改的文字框」）。

一次改动发的是整个框，后送到的盖掉先送到的。连着的时候「正在编辑」的锁挡得住两台一起改；断线的设备挡不住，
它的旧改动连上时会盖掉别人后写的，框要是被删了，它写的字就没了。

断线时的改动带着改之前的字（``base``）。和白板上现在的比：

- 框还是那时的字：照常换掉。
- 框被删了，而这台写了字：框留下，是这台写的样子。
- 框里已经是别人后写的字，而这台也写了：别人的留在原处，这台的变成下面一个新框。
- 框里已经是别人后写的字，而这台只挪了框、换了颜色：留别人的。不能为了挪框把旧字盖回去。
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Tuple

from . import models

# 新框和原来的框之间空多少
GAP = 12.0


def twin_id(stroke_id: str, fork: str) -> str:
    """新框的编号。由原来的框和断线时第一步改动的 ``cid`` 算出来：同一次离线改的好几步都落在同一个
    新框里，重发也不会再多出一个。"""
    return "t" + hashlib.sha256(f"{stroke_id}\n{fork}".encode("utf-8")).hexdigest()[:24]


def _moved(stroke: Dict[str, Any], x: float, y: float) -> List[float]:
    left, top, _, right, bottom, _ = stroke["p"]
    return [x, y, 0.0, x + right - left, y + bottom - top, 0.0]


def _beside(stroke: Dict[str, Any], other: Dict[str, Any], canvas: Any) -> List[float]:
    """``stroke`` 放在 ``other`` 下面；大小固定的画布放不下时放上面。"""
    height = stroke["p"][4] - stroke["p"][1]
    y = other["p"][4] + GAP
    if isinstance(canvas, dict) and canvas.get("mode") == "fixed":
        bottom = canvas.get("height")
        if isinstance(bottom, (int, float)) and y + height > bottom:
            y = max(0.0, other["p"][1] - GAP - height)
    return _moved(stroke, other["p"][0], y)


def settle(
    strokes: Dict[str, Dict[str, Any]],
    canvas: Any,
    raw: Dict[str, Any],
    base: Dict[str, Any],
    fork: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """断线时的一个 ``update`` 换成现在该做的操作。

    返回 ``(要应用的操作, 分开的框)``；后者每项是 ``{"from": 原来的编号, "to": 新框的编号或 None,
    "kept": 原来的框现在的样子或 None}``，发给改的那台设备，让它的屏幕跟着换过来。"""
    changed: List[Any] = []
    added: List[Dict[str, Any]] = []
    forked: List[Dict[str, Any]] = []
    for item in raw["strokes"]:
        stroke = models.sanitize_stroke(item)
        before = base.get(stroke["id"]) if stroke is not None else None
        if stroke is None or stroke["tool"] != models.TEXT_TOOL or not isinstance(before, str):
            changed.append(item)
            continue
        stroke_id = stroke["id"]
        current: Optional[Dict[str, Any]] = strokes.get(stroke_id)
        twin = strokes.get(twin_id(stroke_id, fork))
        wrote = stroke["x"] != before
        if twin is not None:
            # 前一步已经分开了，这一步接着改新框；新框的位置不动
            changed.append({**stroke, "id": twin["id"], "p": _moved(stroke, twin["p"][0], twin["p"][1])})
            forked.append({"from": stroke_id, "to": twin["id"], "kept": current})
        elif current is None:
            if wrote:
                stroke.pop("n", None)
                added.append(stroke)
        elif current.get("x") in (before, stroke["x"]):
            changed.append(stroke)
        elif wrote:
            stroke = {**stroke, "id": twin_id(stroke_id, fork), "p": _beside(stroke, current, canvas)}
            stroke.pop("n", None)
            added.append(stroke)
            forked.append({"from": stroke_id, "to": stroke["id"], "kept": current})
        else:
            forked.append({"from": stroke_id, "to": None, "kept": current})
    ops: List[Dict[str, Any]] = []
    if changed:
        ops.append({"op": "update", "strokes": changed})
    if added:
        ops.append({"op": "add", "strokes": added})
    return ops, forked
