"""两台设备改了同一个文字框时怎么合（docs/protocol.md「合并文字框」）。

一次改动发的是整个框，直接换上去就会盖掉别人后写的。所以改动带着改之前的框（``base``），和白板上现在的
（``cur``）、改成的（``mine``）三方合并：位置、大小、字号、颜色各合各的，谁改过就用谁的，都改了用后送到的；
字按字合，任何一边删掉的删掉，两边写的都留下。写在同一处的前后挨着，先到的在前。

网页（web/textmerge.js）用同一套算法预先算出服务端会得到什么，两边的结果必须一个字不差，
tests/fixtures/textmerge.json 同时检查两份实现。改这里就要改那里。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import models

# 坐标差不到这么多算没动：存盘时坐标有取整
EPS = 0.07
SIZE_EPS = 0.001
# 两份字差了这么多处以上就不细比，中间那一截当成整个换过
MAX_EDITS = 1000


class TooLong(ValueError):
    """两边的字合起来超过一个文字框能装的长度。"""


class TooHeavy(Exception):
    """``Work(strict=True)`` 用完了：换个不挡着别人的地方再合。"""


class Work:
    """合并一条消息总共可以比多少步。一条消息最多 8 MB，能装几千个改得面目全非的框，全都细比要几分钟。

    用完之后剩下的不再细比，改过的那一截当成整个换过：两边写的都在，只是可能重复一截。页面不限
    （它只合自己的），所以这时两边算的可能不同，服务端的结果随回执告诉页面。"""

    def __init__(self, left: int, strict: bool = False):
        self.left = left
        self.strict = strict

    def spend(self, steps: int) -> bool:
        self.left -= steps
        if self.left < 0 and self.strict:
            raise TooHeavy
        return self.left >= 0


def _match(a: List[str], b: List[str], work: Optional[Work] = None) -> List[int]:
    """``a`` 里每个字对应 ``b`` 里的第几个，删掉了的是 -1。改动最少的对法（Myers），结果是确定的。"""
    out = [-1] * len(a)
    start = 0
    while start < len(a) and start < len(b) and a[start] == b[start]:
        out[start] = start
        start += 1
    end_a, end_b = len(a), len(b)
    while end_a > start and end_b > start and a[end_a - 1] == b[end_b - 1]:
        end_a -= 1
        end_b -= 1
        out[end_a] = end_b
    n, m = end_a - start, end_b - start
    if not n or not m:
        return out
    most = min(n + m, MAX_EDITS)
    v = [0] * (2 * most + 3)
    off = most + 1
    trace: List[List[int]] = []
    found = False
    for d in range(most + 1):
        if work is not None and not work.spend(d + 1):
            break
        trace.append(v[off - d - 1 : off + d + 2])
        for k in range(-d, d + 1, 2):
            down = k == -d or (k != d and v[off + k - 1] < v[off + k + 1])
            x = v[off + k + 1] if down else v[off + k - 1] + 1
            y = x - k
            while x < n and y < m and a[start + x] == b[start + y]:
                x += 1
                y += 1
            v[off + k] = x
            if x >= n and y >= m:
                found = True
                break
        if found:
            break
    if not found:
        return out
    x, y = n, m
    for d in range(len(trace) - 1, -1, -1):
        row = trace[d]
        k = x - y
        down = k == -d or (k != d and row[d + k] < row[d + k + 2])
        prev_k = k + 1 if down else k - 1
        prev_x = row[d + 1 + prev_k]
        prev_y = prev_x - prev_k
        while x > prev_x and y > prev_y:
            x -= 1
            y -= 1
            out[start + x] = start + y
        x, y = prev_x, prev_y
    return out


def _chars(box: Dict[str, Any]) -> Tuple[List[str], List[bool]]:
    """字和每个字是不是粗体。``b`` 里的位置是网页数的（UTF-16），一个表情占两个。"""
    text = box.get("x") or ""
    ranges = box.get("b") or []
    chars = list(text)
    bold = []
    at = 0
    k = 0
    for char in chars:
        while k + 1 < len(ranges) and at >= ranges[k + 1]:
            k += 2
        bold.append(k + 1 < len(ranges) and at >= ranges[k])
        at += 2 if ord(char) > 0xFFFF else 1
    return chars, bold


def merge_text(
    base: Dict[str, Any], cur: Dict[str, Any], mine: Dict[str, Any], work: Optional[Work] = None
) -> Tuple[str, List[int]]:
    """返回合并后的字和粗体区间。"""
    b, b_bold = _chars(base)
    c, c_bold = _chars(cur)
    m, m_bold = _chars(mine)
    to_c, to_m = _match(b, c, work), _match(b, m, work)
    from_c, from_m = set(to_c), set(to_m)  # 原来就有的字在各自那份里的位置
    out: List[Tuple[str, bool]] = []
    at_c = at_m = 0
    for i in range(len(b) + 1):
        last = i == len(b)
        if not last and (to_c[i] < 0 or to_m[i] < 0):
            continue
        end_c = len(c) if last else to_c[i]
        end_m = len(m) if last else to_m[i]
        # 两个都还在的字之间，两边各自写的
        new_c = [j for j in range(at_c, end_c) if j not in from_c]
        new_m = [j for j in range(at_m, end_m) if j not in from_m]
        text_c = [c[j] for j in new_c]
        text_m = [m[j] for j in new_m]
        if text_m[: len(text_c)] == text_c:
            new_c = []  # 一样的只算一次；一段是另一段的开头时取长的：回执丢了重发的就是这样
        elif text_c[: len(text_m)] == text_m:
            new_m = []
        out += [(c[j], c_bold[j]) for j in new_c]
        out += [(m[j], m_bold[j]) for j in new_m]
        if not last:
            theirs, ours = c_bold[to_c[i]], m_bold[to_m[i]]
            out.append((b[i], ours if ours != b_bold[i] else theirs))
            at_c, at_m = end_c + 1, end_m + 1
    ranges: List[int] = []
    at = 0
    for char, bold in out:
        size = 2 if ord(char) > 0xFFFF else 1
        if bold:
            if ranges and ranges[-1] == at:
                ranges[-1] = at + size
            else:
                ranges += [at, at + size]
        at += size
    return "".join(char for char, _ in out), ranges


def _frame(box: Dict[str, Any]) -> List[float]:
    left, top, _, right, bottom, _ = box["p"]
    return [left, top, right - left, bottom - top]


def _near(a: float, b: float, eps: float = EPS) -> bool:
    return abs(a - b) < eps


def same_box(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """两份框的内容是不是一样（不看层叠顺序和自动换行的位置）。"""
    return (
        a.get("x") == b.get("x")
        and (a.get("b") or []) == (b.get("b") or [])
        and a.get("color") == b.get("color")
        and bool(a.get("aw")) == bool(b.get("aw"))
        and _near(a["fs"], b["fs"], SIZE_EPS)
        and _near(a.get("lh") or 0, b.get("lh") or 0, SIZE_EPS)
        and all(_near(p, q) for p, q in zip(a["p"], b["p"]))
    )


def merge_box(
    base: Dict[str, Any], cur: Dict[str, Any], mine: Dict[str, Any], work: Optional[Work] = None
) -> Dict[str, Any]:
    """三方合并一个框，见模块说明。"""
    out = dict(cur)
    for key in ("color", "aw", "lh", "dev"):
        if mine.get(key) != base.get(key):
            out.pop(key, None)
            if mine.get(key) is not None:
                out[key] = mine[key]
    if not _near(mine["fs"], base["fs"], SIZE_EPS):
        out["fs"] = mine["fs"]
    old, now, new = _frame(base), _frame(cur), _frame(mine)
    # 位置是一项：两台拖到两个地方时，不能横着用这台的、竖着用那台的
    moved = not (_near(old[0], new[0]) and _near(old[1], new[1]))
    frame = new[:2] if moved else now[:2]
    frame += [now[i] if _near(old[i], new[i]) else new[i] for i in (2, 3)]
    out["p"] = [frame[0], frame[1], 0.0, frame[0] + frame[2], frame[1] + frame[3], 0.0]
    text, bold = merge_text(base, cur, mine, work)
    out["x"] = text
    out.pop("b", None)
    out.pop("br", None)
    if bold:
        out["b"] = bold
    if not out.get("aw"):
        # 自动换行的位置是网页量出来的：和哪一份排得一样就用哪一份的，都不一样就不带，看的设备自己量
        for one in (mine, cur):
            same = one.get("x") == text and (one.get("b") or []) == bold and _near(one["fs"], out["fs"], SIZE_EPS)
            if same and _near(one["p"][3] - one["p"][0], frame[2]):
                if one.get("br"):
                    out["br"] = one["br"]
                break
    return out


def _base(base: Any, stroke_id: str) -> Optional[Dict[str, Any]]:
    one = models.sanitize_stroke(base.get(stroke_id)) if isinstance(base, dict) else None
    return one if one is not None and one["tool"] == models.TEXT_TOOL and one["id"] == stroke_id else None


def boxes_of(base: Any) -> List[str]:
    """``settle`` 会去看白板上的哪些框。"""
    return [key for key in base if isinstance(key, str)] if isinstance(base, dict) else []


def settle(
    strokes: Dict[str, Optional[Dict[str, Any]]], raw: Dict[str, Any], base: Any, work: Optional[Work] = None
) -> Tuple[List[Dict[str, Any]], Dict]:
    """把带着 ``base`` 的 ``update``、``remove`` 换成现在该做的操作。

    返回 ``(要应用的操作, {编号: 发来的样子})``；后者是带了 ``base`` 的那些框（删除是 None），应用之后和
    白板上的比，不一样的要告诉发来的设备。``base`` 里没有的、不是文字框的照旧。只看 ``strokes``
    里 ``base`` 有的那几个，不改它。``work``：最多比多少步。"""
    kind = raw.get("op")
    sent: Dict[str, Optional[Dict[str, Any]]] = {}
    if not isinstance(base, dict) or not base:
        return [raw], sent
    if kind == "remove":
        ids = models.sanitize_ids(raw.get("ids"))
        gone = []
        for stroke_id in ids:
            before, cur = _base(base, stroke_id), strokes.get(stroke_id)
            if before is not None:
                sent[stroke_id] = None
                if cur is not None and cur["tool"] == models.TEXT_TOOL and not same_box(before, cur):
                    continue  # 删的时候不知道别人改过：框留下
            gone.append(stroke_id)
        return [{**raw, "ids": gone}], sent
    if kind != "update" or not isinstance(raw.get("strokes"), list):
        return [raw], sent
    changed: List[Any] = []
    back: List[Dict[str, Any]] = []
    for item in raw["strokes"]:
        mine = models.sanitize_stroke(item)
        before = _base(base, mine["id"]) if mine is not None and mine["tool"] == models.TEXT_TOOL else None
        if before is None:
            changed.append(item)
            continue
        cur = strokes.get(mine["id"])
        sent[mine["id"]] = mine
        if cur is None:
            if not same_box(before, mine):
                back.append(mine)  # 改的时候不知道别人删了：框留下
            continue
        merged = merge_box(before, cur, mine, work)
        if len(merged["x"]) > models.MAX_TEXT_CHARS:
            raise TooLong(mine["id"])
        if merged != cur:
            changed.append(merged)
    ops: List[Dict[str, Any]] = []
    if changed:
        ops.append({"op": "update", "strokes": changed})
    if back:
        ops.append({"op": "restore", "strokes": back})
    return ops, sent
