"""把白板笔迹写成 PDF 内容流。

导出 PDF 时不重排原文件：新内容流以 ``/Contents`` 数组的形式追加在原有
内容流后面，原始那几个流对象一个字节都不动，所以体积基本只增加笔迹本身。

笔迹的编码方式经过测量后定成这样（详见 docs/format.md）：

* 用笔画的全部采样点算轮廓，和屏幕上一样。以前先做一次 Ramer–Douglas–Peucker
  抽稀省体积，但轮廓是按点一路平滑出来的，少了点整条线就往弯的内侧收、收尾的
  急弯短一截，最多偏出三十个单位（用户 2026-12-06 反馈导出和屏幕对不上）。抽稀
  轮廓本身也不行：轮廓点是二次贝塞尔的控制点，删掉一个曲线就变形。不抽稀体积大
  一半，每笔也就一千字节上下；
* 坐标按 1/16 pt 取整，靠 ``cm`` 缩放回去，整数比小数好压得多。原来是 1/4 pt：细笔只有 1.5 pt 宽，放大了看
  边上全是锯齿，笔锋更画不出来；
* 钢笔和马克笔的每一笔都是「一次填充闭合轮廓」，和屏幕上的画法逐段对应：两侧是穿过中点的
  曲线，笔尖是半圆；
* 荧光笔是扁笔尖扫过的一串凸多边形，往回折一次多填一层；和底下的
  东西取深的那个（/BM /Darken），不把字盖淡。

结果是压缩后每笔一千多字节。
"""

from __future__ import annotations

import math
import zlib
from itertools import groupby
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Sequence, Set, Tuple


# 与前端 stroke.js 的 TOOLS 保持一致。这里只取透明度：笔宽在落笔时就已经
# 乘过工具倍数了（input.js 里 `w: tool.width * scale`），再乘一次就会粗一大圈。
ALPHA = {"pen": 1.0, "marker": 1.0, "highlighter": 0.8}
# 荧光笔最少的浓度，和 stroke.js 的 HIGHLIGHT_MIN_ALPHA 一致
HIGHLIGHT_MIN_ALPHA = 0.3

QUANT = 16  # 坐标网格：1/16 pt


# 轮廓的几个常数，必须和 stroke.js 的同名常数一致，为什么这么取写在那边。
START_NOISE = 1.0
MAX_NUDGE = 0.5
MIN_SPACING = 0.2
TURN_STEP = math.pi / 12
TURN_COS = math.cos(TURN_STEP)

# 荧光笔的扁笔尖，必须和 stroke.js 的同名常数一致，尺寸怎么来的写在那边。
NIB_THICKNESS = 0.26
NIB_CORNER = 0.07
EVEN_NIB = 0.25
EVEN_TOLERANCE = 1 / 1000
SWEEP_TOLERANCE = 1 / 250
_HALF_SQRT3 = math.sqrt(3) / 2
_QUARTER = ((1.0, 0.0), (_HALF_SQRT3, 0.5), (0.5, _HALF_SQRT3), (0.0, 1.0))
_COS15 = (math.sqrt(6) + math.sqrt(2)) / 4
_SIN15 = (math.sqrt(6) - math.sqrt(2)) / 4
_HALF_SQRT2 = math.sqrt(2) / 2
_ROUND = (
    (1.0, 0.0),
    (_COS15, _SIN15),
    (_HALF_SQRT3, 0.5),
    (_HALF_SQRT2, _HALF_SQRT2),
    (0.5, _HALF_SQRT3),
    (_SIN15, _COS15),
)


# 压感变成粗细的常数，必须和 stroke.js 的同名常数一致，那边有为什么这么取的说明；tests/test_docs.py
# 会把两边对起来。前三个是新曲线，后三个是旧曲线。
PEN_LEAST = 0.55
PEN_GAIN = 1.1
PEN_MOST = 1.3
PEN_KNEE = 0.05
PEN_FLOOR = 0.2
PEN_GAMMA = 1.2


def pen_force(pressure: float) -> float:
    """压感读数展开成 0～1 的力度，公式与 stroke.js 的 penForce 相同。"""
    p = 0.0 if pressure < 0 else (1.0 if pressure > 1 else pressure)
    return p * (1 + PEN_KNEE) / (p + PEN_KNEE)


def radius(tool: str, width: float, pressure: float, tip: int = 0) -> float:
    """单点半径，公式与 stroke.js 的 strokeRadius 相同。"""
    half = max(0.3, width / 2)
    if tool != "pen":
        return half
    if tip:
        p = 0.0 if pressure < 0 else (1.0 if pressure > 1 else pressure)
        return half * min(PEN_MOST, PEN_LEAST + PEN_GAIN * p)
    return half * (PEN_FLOOR + (1 - PEN_FLOOR) * pen_force(pressure) ** PEN_GAMMA)


# stroke.tip 的四位：起笔收尖、收笔收尖、粗细用新曲线（4）、采样稀
TIP_START = 1
TIP_END = 2
TIP_SPARSE = 8
PEN_TIP = 7
SPARSE_GAP = 1.8


def _stored(pressure: float) -> int:
    p = 0.0 if pressure < 0 else (1.0 if pressure > 1 else pressure)
    return math.floor(p * 255 + 0.5)


def _is_even(points: Sequence[Tuple[float, float, float]], tip: int) -> bool:
    return not tip and all(_stored(p[2]) == _stored(points[0][2]) for p in points)


def stroke_tip(points: Sequence[Tuple[float, float, float]], tool: str, cut: int = 0, tip: int = 0) -> int:
    """这一笔用哪条粗细曲线、哪几头收尖，和 stroke.js 的 strokeTip 相同，旧笔画怎么认写在那边。"""
    if tool != "pen":
        return 0
    if tip:
        return tip
    if cut & 1 or len(points) < 2 or _stored(points[0][2]) == 255 or _is_even(points, 0):
        return 0
    return PEN_TIP


def _is_sparse(points: Sequence[Tuple[float, float, float]], tip: int) -> bool:
    """采样点是不是很稀，和 stroke.js 的 isSparse 相同。"""
    if tip:
        return bool(tip & TIP_SPARSE)
    far = 0
    for (ax, ay, _), (bx, by, _) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        if dx * dx + dy * dy > SPARSE_GAP * SPARSE_GAP:
            far += 1
    return far * 2 > len(points) - 1


def ink_alpha(tool: str, color: str) -> float:
    """这一笔的不透明度，和 stroke.js 的 inkAlpha 相同：荧光笔颜色越深越淡，不把字盖住。"""
    alpha = ALPHA.get(tool, 1.0)
    if tool != "highlighter":
        return alpha
    red, green, blue = (round(v * 255) for v in rgb(color))
    luma = (0.299 * red + 0.587 * green + 0.114 * blue) / 255
    light = min(1.0, max(0.0, (luma - 0.15) / 0.3))
    return math.floor((HIGHLIGHT_MIN_ALPHA + (alpha - HIGHLIGHT_MIN_ALPHA) * light) * 100 + 0.5) / 100


def is_dark(paper: str) -> bool:
    """纸是不是深色的：荧光笔在深色纸上改用 /Lighten，和屏幕一样（renderer.js 的 darkPaper）。"""
    red, green, blue = (v * 255 for v in rgb(paper))
    return 0.299 * red + 0.587 * green + 0.114 * blue < 128


def points_of(stroke: Dict) -> List[Tuple[float, float, float]]:
    flat = stroke.get("p") or []
    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat) - 2, 3)]


def simplify(points: Sequence[Tuple[float, float, float]], eps: float):
    """Ramer–Douglas–Peucker；压感跟着保留下来的点一起走。"""
    if len(points) < 3 or eps <= 0:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = points[a][0], points[a][1]
        dx, dy = points[b][0] - ax, points[b][1] - ay
        span = dx * dx + dy * dy
        best, best_i = -1.0, -1
        for i in range(a + 1, b):
            px, py = points[i][0], points[i][1]
            t = 0.0 if span <= 0 else ((px - ax) * dx + (py - ay) * dy) / span
            t = 0.0 if t < 0 else (1.0 if t > 1 else t)
            d = math.hypot(px - (ax + dx * t), py - (ay + dy * t))
            if d > best:
                best, best_i = d, i
        if best_i > 0 and best > eps:
            keep[best_i] = True
            stack.append((a, best_i))
            stack.append((best_i, b))
    return [p for p, k in zip(points, keep) if k]


# 手写的点怎么平滑、怎么连成曲线、两头怎么收尖，必须和 stroke.js 的同名常数一致，为什么这么取写在那边。
PLACE = (
    ((1,), 1),
    ((2, 1), 4),
    ((6, 4, 1), 16),
    ((58, 38, 6, -3), 140),
    ((26, 22, 10, -1, -2), 84),
    ((148, 124, 61, 4, -9, -2), 504),
)
WEIGHT = (
    ((1,), 1),
    ((2, 1), 4),
    ((6, 4, 1), 16),
    ((20, 15, 6, 1), 64),
    ((70, 56, 28, 8, 1), 256),
    ((252, 210, 120, 45, 10, 1), 1024),
    ((924, 792, 495, 220, 66, 12, 1), 4096),
)
BEND = 0.2
VEER = 0.2
MOST_STEPS = 8
START_TAPER = 1.5
END_TAPER = 2.4
START_TIP = 0.6
END_TIP = 0.65
TAPER_STEP = 0.4
TAP = 1.5
SHORT = 4
DOT = 0.9

Path = List[Tuple[float, float, float]]


def _samples_of(points: Sequence[Tuple[float, float, float]]) -> Path:
    """起笔的抖动去掉，和 stroke.js 的 samplesOf 相同。"""
    raw: Path = []
    for i, (x, y, third) in enumerate(points):
        if len(raw) == 1 and i + 1 < len(points):
            dx, dy = x - raw[0][0], y - raw[0][1]
            if dx * dx + dy * dy < START_NOISE * START_NOISE:
                raw[0] = (raw[0][0], raw[0][1], max(raw[0][2], third))
                continue
        raw.append((x, y, third))
    return raw


def _even_path(raw: Path) -> Path:
    """形状识别画的图形走过的路径，和 stroke.js 的 evenPath 相同。"""
    out = []
    for i, b in enumerate(raw):
        if i == 0 or i + 1 == len(raw):
            out.append(b)
            continue
        a, c = raw[i - 1], raw[i + 1]
        dx = (a[0] - 2 * b[0] + c[0]) / 4
        dy = (a[1] - 2 * b[1] + c[1]) / 4
        k = min(1.0, MAX_NUDGE / (math.sqrt(dx * dx + dy * dy) or 1.0))
        out.append((b[0] + dx * k, b[1] + dy * k, (a[2] + 2 * b[2] + c[2]) / 4))
    return out


def _blend(values: Sequence[float], i: int, windows) -> float:
    reach = min(len(windows) - 1, i, len(values) - 1 - i)
    weights, total = windows[reach]
    out = weights[0] * values[i]
    for j in range(1, reach + 1):
        out += weights[j] * (values[i - j] + values[i + j])
    return out / total


def _headings(ahead: List[Tuple[float, float, float, float]]) -> List[Tuple[float, ...]]:
    out: List[Tuple[float, ...]] = [ahead[0]]
    for (ax, ay, ar, a), (bx, by, br, b) in zip(ahead, ahead[1:]):
        wa = wb = 0.0
        if a and b:
            sharp = (1 + (ax * bx + ay * by) / (a * b)) / 2
            wa = (sharp * sharp * b) / (a * (a + b))
            wb = (sharp * sharp * a) / (b * (a + b))
        out.append((ax * wa + bx * wb, ay * wa + by * wb, (ar + br) / 2))
    out.append(ahead[-1])
    return out


def _ink_path(raw: Path, dense: Tuple[float, float, float] | None = None) -> Path:
    """手写的笔走过的路径：平滑以后连成曲线，和 stroke.js 的 inkPath 逐句对应。"""
    n = len(raw)
    if n < 2 or (n < 3 and not dense):
        return raw
    xs, ys, rs = ([p[k] for p in raw] for k in range(3))
    at: Path = []
    for i in range(n):
        dx = _blend(xs, i, PLACE) - xs[i]
        dy = _blend(ys, i, PLACE) - ys[i]
        k = min(1.0, MAX_NUDGE / (math.sqrt(dx * dx + dy * dy) or 1.0))
        at.append((xs[i] + dx * k, ys[i] + dy * k, _blend(rs, i, WEIGHT)))
    ahead = []
    left = 0.0 if dense and dense[1] else math.inf  # 末尾不收尖就不用知道离终点多远
    for a, b in zip(at, at[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.sqrt(dx * dx + dy * dy)
        ahead.append((dx, dy, b[2] - a[2], d))
        left += d
    heading = _headings(ahead)
    out = [at[0]]
    gone = 0.0
    for i, (dx, dy, dr, d) in enumerate(ahead):
        ux, uy, ur = (heading[i][0] * d, heading[i][1] * d, heading[i][2]) if i else (dx, dy, dr)
        after = heading[i + 1]
        vx, vy, vr = (after[0] * d, after[1] * d, after[2]) if i + 2 < n else (dx, dy, dr)
        off = math.sqrt((ux - dx) * (ux - dx) + (uy - dy) * (uy - dy))
        end = math.sqrt((vx - dx) * (vx - dx) + (vy - dy) * (vy - dy))
        bend = off + end + max(off, end)
        left -= d
        gap = dense[2] if dense and (gone < dense[0] or left < dense[1]) else math.inf
        gone += d
        steps = 1
        while steps < MOST_STEPS and (
            2 * bend > BEND * steps * steps or off + end > VEER * d * steps or d > gap * steps
        ):
            steps += 1
        x, y, r = at[i]
        for k in range(1, steps):
            t = k / steps
            u = 1 - t
            far = t * t * (3 - 2 * t)
            lead = t * u * u
            lag = t * t * u
            out.append(
                (
                    x + dx * far + ux * lead - vx * lag,
                    y + dy * far + uy * lead - vy * lag,
                    r + dr * far + ur * lead - vr * lag,
                )
            )
        out.append(at[i + 1])
    return out


# 采样稀的一笔怎么连成曲线，和 stroke.js 里「采样稀的笔画」那一节逐句对应，为什么这样做写在那边。
SPARSE_LOOSE = 0.07
SPARSE_NUDGE = 0.2
SPARSE_CORNER = -0.6427876096865394
HOOK = 0.6
MOST_HOOK = 2
HOOK_TURN = 0.3420201433256687
SPARSE_STEPS = 100


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt((b[0] - a[0]) * (b[0] - a[0]) + (b[1] - a[1]) * (b[1] - a[1]))


def _straightness(a: Sequence[float], b: Sequence[float], c: Sequence[float]) -> float:
    px, py, qx, qy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
    return (px * qx + py * qy) / (math.sqrt((px * px + py * py) * (qx * qx + qy * qy)) or 1.0)


def _without_hook(raw: Path, w: float) -> Path:
    most = min(HOOK * w, MOST_HOOK)
    skip = 0
    while len(raw) - skip > 3 and skip < 2:
        a, b, c = raw[skip : skip + 3]
        if _distance(a, b) >= most or _straightness(a, b, c) > HOOK_TURN:
            break
        skip += 1
    if not skip:
        return raw
    x, y, _ = raw[skip]
    return [(x, y, max(p[2] for p in raw[: skip + 1])), *raw[skip + 1 :]]


def _sparse_path(given: Path, w: float, dense: Tuple[float, float, float] | None, ends: Tuple[bool, bool]) -> Path:
    raw = [p for i, p in enumerate(given) if i == 0 or _distance(p, given[i - 1]) > 1e-6]
    if ends[0]:
        raw = _without_hook(raw, w)
    if ends[1]:
        raw = _without_hook(raw[::-1], w)[::-1]
    n = len(raw)
    if n < 2:
        return raw
    rs = [p[2] for p in raw]
    at = [(x, y, _blend(rs, i, WEIGHT[:3])) for i, (x, y, _) in enumerate(raw)]
    left = 0.0
    for a, b in zip(at, at[1:]):
        left += _distance(a, b)
    gone = 0.0
    out = [at[0]]
    start = 0
    while start + 1 < n:
        to = start + 1
        while to + 1 < n and _straightness(at[to - 1], at[to], at[to + 1]) > SPARSE_CORNER:
            to += 1
        place, bend, h = _relax(at[start : to + 1])
        for i in range(len(place) - 1):
            a, b, p, q = place[i], place[i + 1], bend[i], bend[i + 1]
            d = _distance(at[start + i], at[start + i + 1])
            k = h[i] * h[i] / 6
            curl = 6 * k * (math.sqrt(p[0] * p[0] + p[1] * p[1]) + math.sqrt(q[0] * q[0] + q[1] * q[1]))
            left -= d
            gap = dense[2] if dense and (gone < dense[0] or left < dense[1]) else math.inf
            gone += d
            steps = 1
            while steps < SPARSE_STEPS and (curl > BEND * steps * steps or curl > VEER * d * steps or d > gap * steps):
                steps += 1
            for j in range(1, steps + 1):
                t = j / steps
                u = 1 - t
                pu = k * (u * u * u - u)
                qt = k * (t * t * t - t)
                out.append(
                    (
                        u * a[0] + t * b[0] + pu * p[0] + qt * q[0],
                        u * a[1] + t * b[1] + pu * p[1] + qt * q[1],
                        u * a[2] + t * b[2],
                    )
                )
        start = to
    return out


def _relax(points: Path) -> Tuple[Path, List[Tuple[float, float]], List[float]]:
    """平滑样条，和 stroke.js 的 relax 相同。"""
    n = len(points)
    d = [_distance(a, b) for a, b in zip(points, points[1:])]
    h = [math.sqrt(v) * math.sqrt(math.sqrt(v)) for v in d]
    m = n - 2
    if m < 1:
        return list(points), [(0.0, 0.0)] * n, h
    near = [min(a, b) for a, b in zip(h, h[1:])]
    loose = [0.0, *(SPARSE_LOOSE * v * v * v for v in near), 0.0]
    one = [1 / h[i] for i in range(m)]
    two = [-1 / h[i] - 1 / h[i + 1] for i in range(m)]
    three = [1 / h[i + 1] for i in range(m)]
    first: List[float] = []
    second: List[float] = []
    diagonal: List[float] = []
    zs: List[Tuple[float, float]] = []
    for i in range(m):
        l2 = (three[i - 2] * one[i] * loose[i]) / diagonal[i - 2] if i > 1 else 0.0
        l1 = 0.0
        if i > 0:
            beside = h[i] / 6 + two[i - 1] * one[i] * loose[i] + three[i - 1] * two[i] * loose[i + 1]
            l1 = (beside - (l2 * diagonal[i - 2] * first[i - 1] if i > 1 else 0.0)) / diagonal[i - 1]
        own = (h[i] + h[i + 1]) / 3
        own += one[i] * one[i] * loose[i] + two[i] * two[i] * loose[i + 1] + three[i] * three[i] * loose[i + 2]
        if i > 0:
            own -= l1 * l1 * diagonal[i - 1]
        if i > 1:
            own -= l2 * l2 * diagonal[i - 2]
        first.append(l1)
        second.append(l2)
        diagonal.append(own)
        row = []
        for k in (0, 1):
            a, b, c = points[i][k], points[i + 1][k], points[i + 2][k]
            v = (c - b) / h[i + 1] - (b - a) / h[i]
            if i > 0:
                v -= l1 * zs[i - 1][k]
            if i > 1:
                v -= l2 * zs[i - 2][k]
            row.append(v)
        zs.append((row[0], row[1]))
    bend = [(0.0, 0.0)] * n
    for i in range(m - 1, -1, -1):
        row = []
        for k in (0, 1):
            v = zs[i][k] / diagonal[i]
            if i + 1 < m:
                v -= first[i + 1] * bend[i + 2][k]
            if i + 2 < m:
                v -= second[i + 2] * bend[i + 3][k]
            row.append(v)
        bend[i + 1] = (row[0], row[1])
    place = [points[0]]
    for i in range(1, m + 1):
        (px, py), (qx, qy), (rx, ry) = bend[i - 1 : i + 2]
        dx = -loose[i] * ((rx - qx) / h[i] - (qx - px) / h[i - 1])
        dy = -loose[i] * ((ry - qy) / h[i] - (qy - py) / h[i - 1])
        share = min(1.0, SPARSE_NUDGE * min(d[i - 1], d[i]) / (math.sqrt(dx * dx + dy * dy) or 1.0))
        x, y, r = points[i]
        place.append((x + dx * share, y + dy * share, r))
    place.append(points[-1])
    return place, bend, h


def _taper(path: Path, w: float, start: bool, end: bool, whole: bool) -> Path:
    """起笔、收笔收尖，和 stroke.js 的 taper 相同。"""
    along = [0.0]
    for a, b in zip(path, path[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        along.append(along[-1] + math.sqrt(dx * dx + dy * dy))
    total = along[-1]
    full = max(0.0, min(1.0, (total / w - TAP) / (SHORT - TAP))) if whole else 1.0
    dot = (w / 2) * DOT * (1 - full)

    def ease(tip: float, r: float, x: float) -> float:
        least = tip * w / 2
        return r if x >= 1 or r <= least else least + (r - least) * x * (2 - x)

    out = []
    for (x, y, r), s in zip(path, along):
        thin = r
        if start:
            thin = ease(START_TIP, r, s / (START_TAPER * w))
        if end:
            thin = min(thin, ease(END_TIP, r, (total - s) / (END_TAPER * w)))
        out.append((x, y, max(r + (thin - r) * full, dot)))
    return out


def outline_points(
    points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0, tip: int = 0
) -> List[Tuple[float, float]]:
    """笔画的轮廓点列，和 stroke.js 的 strokeOutline 一样；两边都对着 tests/fixtures/outlines/ 的标准样例测。"""
    return _round_outline(pen_path(points, tool, width, cut, tip), cut)


def pen_path(points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0, tip: int = 0) -> Path:
    """圆笔尖走过的路径 ``(x, y, 半径)``，和 stroke.js 的 penPath 相同。"""
    sparse = _is_sparse(points, tip)
    even = _is_even(points, tip)
    tip = stroke_tip(points, tool, cut, tip)
    w = max(width, 0.6)
    raw = _samples_of([(x, y, radius(tool, width, pr, tip)) for x, y, pr in points])
    start = bool(tip & TIP_START and not cut & 1)
    end = bool(tip & TIP_END and not cut & 2)
    dense = (START_TAPER * w if start else 0.0, END_TAPER * w if end else 0.0, TAPER_STEP * w) if tip else None
    if even:
        smooth = _even_path(raw)
    elif sparse:
        smooth = _sparse_path(raw, w, dense, (not cut & 1, not cut & 2))
    else:
        smooth = _ink_path(raw, dense)
    if start or end:
        smooth = _taper(smooth, w, start, end, cut == 0)
    near = min(w / 10, MIN_SPACING)
    path: Path = []
    for i, (x, y, r) in enumerate(smooth):
        last = i + 1 == len(smooth)
        keep = True
        while path:
            px, py, pr = path[-1]
            d = math.sqrt((x - px) * (x - px) + (y - py) * (y - py))
            if d <= pr - r:
                keep = False
                break
            if d > r - pr:
                if d < near and not last:
                    keep = False
                    break
                if d >= near or len(path) == 1:
                    break
            path.pop()
        if keep:
            path.append((x, y, r))
    return path


def _outline_arc(out: List, point, normal, sweep_by: float) -> None:
    (x, y, r), (nx, ny) = point, normal
    steps = max(1, math.ceil(abs(sweep_by) / TURN_STEP - 1e-9))
    for k in range(steps + 1):
        c, s = math.cos(sweep_by * k / steps), math.sin(sweep_by * k / steps)
        out.append((x + r * (nx * c - ny * s), y + r * (nx * s + ny * c)))


def _round_outline(path: List[Tuple[float, float, float]], cut: int) -> List[Tuple[float, float]]:
    """圆笔尖沿 ``path``（``(x, y, 半径)``）扫过的轮廓，和 stroke.js 的 roundOutline 逐句对应。"""
    n = len(path)
    if n == 1:
        dot: List[Tuple[float, float]] = []
        _outline_arc(dot, path[0], (1.0, 0.0), 2 * math.pi)
        return dot
    length, side = [], []
    for a, b in zip(path, path[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.sqrt(dx * dx + dy * dy)
        length.append(d)
        side.append((-dy / d, dx / d))
    mean, split = [side[0]], [False]
    for i in range(1, n - 1):
        (ax, ay), (bx, by) = side[i - 1], side[i]
        split.append(ax * bx + ay * by < TURN_COS)
        m = math.sqrt((ax + bx) * (ax + bx) + (ay + by) * (ay + by)) or 1.0
        mean.append(((ax + bx) / m, (ay + by) / m))
    mean.append(side[n - 2])
    split.append(False)

    def along(at: int, sx: float, sy: float) -> float:
        return 0.0 if split[at] else (mean[at][0] * sy - mean[at][1] * sx) * path[at][2]

    again = True
    while again:
        again = False
        for i in range(n - 1):
            slip = along(i + 1, *side[i]) - along(i, *side[i])
            if length[i] - abs(slip) > 1e-9:
                continue
            for at in (i, i + 1):
                if at not in (0, n - 1) and not split[at]:
                    split[at] = again = True

    left: List[Tuple[float, float]] = []
    right: List[Tuple[float, float]] = []
    for i, (x, y, r) in enumerate(path):

        def push(out, normal, sign):
            out.append((x + normal[0] * r * sign, y + normal[1] * r * sign))

        if not split[i]:
            push(left, mean[i], 1)
            push(right, mean[i], -1)
            continue
        a, b = side[i - 1], side[i]
        turn = math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1])
        inner, outer, sign = (left, right, 1) if turn > 0 else (right, left, -1)
        push(inner, a, sign)
        inner += [(x, y), (x, y)]
        push(inner, b, sign)
        _outline_arc(outer, path[i], (-a[0] * sign, -a[1] * sign), turn)

    def cap(at: int, flat: int, normal) -> List[Tuple[float, float]]:
        out: List[Tuple[float, float]] = []
        if not flat:
            _outline_arc(out, path[at], normal, -math.pi)
        else:
            x, y, r = path[at]
            out = [(x + normal[0] * r * sign, y + normal[1] * r * sign) for sign in (1, 1, -1, -1)]
        return out

    start = (-side[0][0], -side[0][1])
    return left + cap(n - 1, cut & 2, side[n - 2]) + right[::-1] + cap(0, cut & 1, start)


# ------------------------------------------------------------- 荧光笔的扁笔尖
#
# 和 stroke.js 里「荧光笔的扁笔尖」那一节逐句对应，为什么这样做写在那边。

Poly = List[Tuple[float, float]]


def _nib(width: float, even: bool = False) -> Poly:
    w = max(width, 0.6)
    if even:
        r = w * EVEN_NIB
        out = [(r * x, r * y) for x, y in _ROUND]
        out += [(-r * y, r * x) for x, y in _ROUND]
        out += [(-r * x, -r * y) for x, y in _ROUND]
        out += [(r * y, -r * x) for x, y in _ROUND]
        return out
    r = w * NIB_CORNER
    cx = (w * NIB_THICKNESS) / 2 - r
    cy = w / 2 - r
    out = [(cx + r * x, cy + r * y) for x, y in _QUARTER]
    out += [(-cx - r * y, cy + r * x) for x, y in _QUARTER]
    out += [(-cx - r * x, -cy - r * y) for x, y in _QUARTER]
    out += [(cx + r * y, -cy - r * x) for x, y in _QUARTER]
    return out


def _sweep_nib(nib: Poly, a: Tuple[float, float], b: Tuple[float, float]) -> Poly:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = len(nib)

    def ahead(i: int) -> bool:
        p, q = nib[i % n], nib[(i + 1) % n]
        return (q[1] - p[1]) * dx - (q[0] - p[0]) * dy > 0

    out: Poly = []
    before = ahead(n - 1)
    for i, (x, y) in enumerate(nib):
        after = ahead(i)
        if before:
            out.append((b[0] + x, b[1] + y))
        if not before or not after:
            out.append((a[0] + x, a[1] + y))
        if not before and after:
            out.append((b[0] + x, b[1] + y))
        before = after
    return out


def _clip_half(poly: Poly, at: Tuple[float, float], direction: Tuple[float, float]) -> Poly:
    def side(p):
        return (p[0] - at[0]) * direction[0] + (p[1] - at[1]) * direction[1]

    out: Poly = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        sp, sq = side(p), side(q)
        if sp >= 0:
            out.append(p)
        if (sp >= 0) != (sq >= 0):
            t = sp / (sp - sq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def _bend(pts: Poly, tol: float) -> Poly:
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    fx, fy = pts[0]
    for (cx, cy), (nx, ny) in zip(pts[1:-1], pts[2:]):
        tx, ty = (cx + nx) / 2, (cy + ny) / 2
        ex, ey = fx - 2 * cx + tx, fy - 2 * cy + ty
        steps = 1
        while steps < 32 and math.sqrt(ex * ex + ey * ey) > 4 * tol * steps * steps:
            steps += 1
        for k in range(1, steps + 1):
            t = k / steps
            u = 1 - t
            out.append((u * u * fx + 2 * u * t * cx + t * t * tx, u * u * fy + 2 * u * t * cy + t * t * ty))
        fx, fy = tx, ty
    out.append(pts[-1])
    return out


def _thin_path(pts: Poly, tol: float) -> Poly:
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        dx, dy = pts[b][0] - ax, pts[b][1] - ay
        span = dx * dx + dy * dy
        best, far = tol * tol, -1
        for i in range(a + 1, b):
            px, py = pts[i][0] - ax, pts[i][1] - ay
            t = min(1.0, max(0.0, (px * dx + py * dy) / span)) if span > 0 else 0.0
            ex, ey = px - dx * t, py - dy * t
            d = ex * ex + ey * ey
            if d > best * (1 + 1e-6):  # 余量的用处见 stroke.js
                best, far = d, i
        if far < 0:
            continue
        keep[far] = True
        stack.append((a, far))
        stack.append((far, b))
    return [p for p, k in zip(pts, keep) if k]


def _fold_runs(pts: Poly, slack: float) -> List[Poly]:
    values = [p[0] for p in pts]
    if max(values) - min(values) <= slack:
        values = [p[1] for p in pts]
    runs: List[Poly] = []
    start = far = heading = 0
    for i in range(1, len(pts)):
        moved = values[i] - values[far]
        if heading == 0:
            if abs(values[i] - values[start]) > slack:
                heading = 1 if values[i] > values[start] else -1
                far = i
        elif moved * heading >= 0:
            far = i
        elif -moved * heading > slack:
            runs.append(pts[start : far + 1])
            start = far
            heading = -heading
            far = i
    runs.append(pts[start:])
    return runs


def drawn_shape(points: Sequence[Tuple[float, float, float]]) -> Tuple[bool, bool]:
    """是不是形状识别画出来的一笔：``(只涂一层, 用圆笔尖)``。和 stroke.js 的 drawnShape 相同，道理见那边。"""
    if any(p[2] != points[0][2] for p in points):
        return False, False
    runs = list(zip(points, points[1:], points[2:]))
    even = len(points) > 3 and all(b in (a, c) for a, b, c in runs)
    return even or any(a == b == c for a, b, c in runs), even


def _cut_sweep(runs: List[List[Poly]], pts: Poly, reach: float) -> None:
    at = pts[0]
    direction = (pts[1][0] - at[0], pts[1][1] - at[1])
    gone, i = 0.0, 0
    for run in runs:
        for k in range(len(run)):
            if gone > reach:
                return
            run[k] = _clip_half(run[k], at, direction)
            gone += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            i += 1


def sweep(
    points: Sequence[Tuple[float, float, float]], width: float, cut: int = 0, tip: int = 0
) -> List[List[Poly]]:
    """荧光笔的一笔：几层，每层是一串凸多边形。和 stroke.js 的 strokeSweep 一样。"""
    w = max(width, 0.6)
    one, even = drawn_shape(points)
    nib = _nib(width, even)
    raw = _samples_of([(x, y, 0.0) for x, y, _ in points])
    tol = w * (EVEN_TOLERANCE if even else SWEEP_TOLERANCE)
    if _is_even(points, tip):
        pts: Poly = _bend([(x, y) for x, y, _ in _even_path(raw)], tol)
    elif _is_sparse(points, tip):
        pts = [(x, y) for x, y, _ in _sparse_path(raw, w, None, (not cut & 1, not cut & 2))]
    else:
        pts = [(x, y) for x, y, _ in _ink_path(raw)]
    pts = _thin_path(pts, tol)
    if len(pts) < 2:
        return [[[(pts[0][0] + x, pts[0][1] + y) for x, y in nib]]]
    layers = [pts] if one else _fold_runs(pts, w * NIB_THICKNESS)
    runs = [[_sweep_nib(nib, a, b) for a, b in zip(run, run[1:])] for run in layers]
    if cut & 1:
        _cut_sweep(runs, pts, w)
    if cut & 2:
        runs = [run[::-1] for run in runs[::-1]]
        _cut_sweep(runs, pts[::-1], w)
        runs = [run[::-1] for run in runs[::-1]]
    return [[poly for poly in run if len(poly) > 2] for run in runs]


def ink_paths(
    points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0, tip: int = 0
) -> List[List[Tuple]]:
    """一笔的路径，每条各填一次，和 stroke.js 的 strokePaths 一样。"""
    if tool != "highlighter":
        return [outline_path(points, tool, width, cut, tip)]
    paths = []
    for run in sweep(points, width, cut, tip):
        cmds: List[Tuple] = []
        for poly in run:
            cmds.append(("m", *poly[0]))
            cmds.extend(("l", *p) for p in poly[1:])
        if cmds:
            paths.append(cmds)
    return paths


def outline_path(points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0, tip: int = 0):
    """笔画的形状，和 stroke.js 的 strokePaths 画同一个东西。

    返回一串路径指令：``('m', x, y)`` / ``('l', x, y)`` /
    ``('c', x1, y1, x2, y2, x, y)``，按 nonzero 填充。

    轮廓点来自 ``outline_points``，连成闭合回路：二次贝塞尔穿过相邻两点的中点，顶点当控制点。PDF 没有二次贝塞尔，按 ``C1 = P0 + 2/3(Q-P0)``、
    ``C2 = P2 + 2/3(Q-P2)`` 精确升成三次。

    ``cut`` 的两位是像素橡皮切出来的平口：不画圆帽，留下直边。
    """
    if not points:
        return []
    return quad_commands(outline_points(points, tool, width, cut, tip))


def quad_commands(pts: Sequence[Tuple[float, float]]) -> List[Tuple]:
    """轮廓点列画成闭合回路，和 stroke.js 的 quadPath 一一对应。"""
    cmds: List[Tuple] = []
    n = len(pts)
    if n < 4:
        return cmds
    cmds.append(("m", pts[0][0], pts[0][1]))
    cur = pts[0]
    for i in range(1, n - 1):
        a = pts[i]
        b = pts[i + 1]
        end = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        cmds.append(
            (
                "c",
                cur[0] + 2 / 3 * (a[0] - cur[0]),
                cur[1] + 2 / 3 * (a[1] - cur[1]),
                end[0] + 2 / 3 * (a[0] - end[0]),
                end[1] + 2 / 3 * (a[1] - end[1]),
                end[0],
                end[1],
            )
        )
        cur = end
    return cmds


def _capsules(chains: Sequence[Sequence[float]]) -> List[Tuple[float, float, float, float, float]]:
    """把几条胶囊链摊成 ``(x0, y0, x1, y1, r)`` 的列表，顺带抽稀。

    一次擦除拖动会产生上百段，而相邻几段在近乎笔直的一段上几乎完全重合。
    按 RDP 抽稀到 ``r / 6``，形状看不出变化，段数少一个量级。
    """
    out = []
    for chain in chains:
        r = chain[0]
        pts = [(chain[i], chain[i + 1]) for i in range(1, len(chain) - 1, 2)]
        if len(pts) == 1:
            out.append((pts[0][0], pts[0][1], pts[0][0], pts[0][1], r))
            continue
        thin = simplify([(x, y, 1.0) for x, y in pts], r / 6)
        for i in range(len(thin) - 1):
            out.append((thin[i][0], thin[i][1], thin[i + 1][0], thin[i + 1][1], r))
    return out


def _disjoint_groups(caps) -> List[List]:
    """把胶囊分成几组，每组内部互不重叠。

    ``W*`` 是 even-odd：同一条裁剪路径里两段胶囊一旦重叠，重叠处就被算了两次、
    判定成「不裁」——而一次拖动里相邻两段在共用的圆端点处必然重叠，结果是擦痕
    每隔一段就留一块没擦掉。所以不能把它们塞进同一条路径。

    好在裁剪是可以叠加的：`W* n` 连着来几次就是几个区域求交，而
    「补集的交 = 并集的补集」，正是要的结果。组内不重叠就不会互相抵消，
    组数通常只有两三组。
    """
    groups: List[List] = []
    for cap in caps:
        for group in groups:
            if all(not _caps_overlap(cap, other) for other in group):
                group.append(cap)
                break
        else:
            groups.append([cap])
    return groups


def _caps_overlap(a, b) -> bool:
    return _segment_distance(a[0], a[1], a[2], a[3], b[0], b[1], b[2], b[3]) <= a[4] + b[4]


def _segment_distance(ax, ay, bx, by, cx, cy, dx, dy) -> float:
    def point_seg(px, py, qx, qy, rx, ry):
        ux, uy = rx - qx, ry - qy
        span = ux * ux + uy * uy
        t = 0.0 if span <= 0 else ((px - qx) * ux + (py - qy) * uy) / span
        t = 0.0 if t < 0 else (1.0 if t > 1 else t)
        return math.hypot(px - (qx + ux * t), py - (qy + uy * t))

    return min(
        point_seg(ax, ay, cx, cy, dx, dy),
        point_seg(bx, by, cx, cy, dx, dy),
        point_seg(cx, cy, ax, ay, bx, by),
        point_seg(dx, dy, ax, ay, bx, by),
    )


def mask_clips(chains: Sequence[Sequence[float]], bbox: Tuple[float, float, float, float]):
    """啃掉的那几块对应的裁剪路径，一组一条，按顺序求交。

    每一条是「外框减去这一组胶囊」，用 even-odd；组内的胶囊互不重叠，所以不会
    互相抵消。几条依次 `W* n` 叠加，得到的就是「框内、所有胶囊之外」那一块。
    缺口在导出里因此仍然是真矢量，不会退化成一张栅格图。
    """
    x0, y0, x1, y1 = bbox
    clips = []
    for group in _disjoint_groups(_capsules(chains)):
        cmds: List[Tuple] = [
            ("m", x0, y0),
            ("l", x1, y0),
            ("l", x1, y1),
            ("l", x0, y1),
            ("l", x0, y0),
        ]
        for ax, ay, bx, by, r in group:
            if abs(bx - ax) < 1e-9 and abs(by - ay) < 1e-9:
                cmds.append(("m", ax + r, ay))
                _arc(cmds, ax, ay, r, 0.0, 2 * math.pi)
                continue
            a = math.atan2(by - ay, bx - ax) + math.pi / 2
            cmds.append(("m", ax + math.cos(a) * r, ay + math.sin(a) * r))
            cmds.append(("l", bx + math.cos(a) * r, by + math.sin(a) * r))
            _arc(cmds, bx, by, r, a, -math.pi)
            cmds.append(("l", ax + math.cos(a - math.pi) * r, ay + math.sin(a - math.pi) * r))
            _arc(cmds, ax, ay, r, a + math.pi, -math.pi)
        clips.append(cmds)
    return clips


def _arc(cmds: List[Tuple], cx: float, cy: float, r: float, start: float, sweep: float):
    """从 ``start`` 转过 ``sweep``（带符号）的圆弧，按 90° 切段，每段一条三次贝塞尔。

    笔尖以前是十二段折线，光是两个笔尖就要二十四条指令；换成圆弧之后
    半个笔尖两条指令就够，还更圆。折角接头用的也是它。
    """
    angle = start
    x = cx + math.cos(angle) * r
    y = cy + math.sin(angle) * r
    if abs(sweep) < 1e-9:
        return (x, y)
    steps = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 1e-9))
    piece = sweep / steps
    # 控制点长度按张角算，90° 时是 0.5523（四分之一圆弧的标准近似，误差约万分之二）
    k = (4 / 3) * math.tan(piece / 4) * r
    for _ in range(steps):
        nxt = angle + piece
        ex = cx + math.cos(nxt) * r
        ey = cy + math.sin(nxt) * r
        cmds.append(
            (
                "c",
                x - math.sin(angle) * k,
                y + math.cos(angle) * k,
                ex + math.sin(nxt) * k,
                ey - math.cos(nxt) * k,
                ex,
                ey,
            )
        )
        angle, x, y = nxt, ex, ey
    return (x, y)


def flatten(cmds: Sequence[Tuple], steps: int = 8) -> List[Tuple[float, float]]:
    """把路径指令摊成多边形，给栅格化（图片导出）用。"""
    poly: List[Tuple[float, float]] = []
    cursor = (0.0, 0.0)
    for cmd in cmds:
        if cmd[0] == "c":
            x1, y1, x2, y2, x3, y3 = cmd[1:]
            x0, y0 = cursor
            for i in range(1, steps + 1):
                t = i / steps
                u = 1 - t
                poly.append(
                    (
                        u * u * u * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t * t * t * x3,
                        u * u * u * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t * t * t * y3,
                    )
                )
            cursor = (x3, y3)
        else:
            cursor = (cmd[1], cmd[2])
            poly.append(cursor)
    return poly


def _bounds(cmds: Sequence[Tuple]) -> Tuple[float, float, float, float]:
    """路径的包围盒，外扩一点，给裁剪用的外框。"""
    xs = [v for cmd in cmds for v in cmd[1::2]]
    ys = [v for cmd in cmds for v in cmd[2::2]]
    return (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)


def _num(value: float) -> bytes:
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return (text or "0").encode("ascii")


def rgb(color: str) -> Tuple[float, float, float]:
    try:
        return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]
    except (ValueError, IndexError):  # 忽略：笔画颜色读进来时已经校验过，这里只给不合格式的兜底一个墨色
        return (0.1, 0.1, 0.12)


# 图形状态名的第三个字母表示和底下的东西怎么混：``WBn100`` 普通盖上去，``WBd80`` 取深的
# 那个（荧光笔），``WBl80`` 取浅的那个（深色纸上的荧光笔）；后面的数是不透明度的百分数。
#
# 普通的也要写明混合方式：``gs`` 只改它列出来的那几项，不写就接着用上一支荧光笔的，后面的浅色字会消失。
# 1.3.2 及以前导出的 PDF 里有不写混合方式的 ``WBa100``，同名的又不会改（add_resources），所以换了名字
_BLEND = {"n": "/Normal", "d": "/Darken", "l": "/Lighten"}


def _state(tool: str, color: str, dark: bool) -> str:
    kind = ("l" if dark else "d") if tool == "highlighter" else "n"
    return "WB%s%d" % (kind, round(ink_alpha(tool, color) * 100))


class _Writer:
    """按 1/QUANT pt 的网格输出整数坐标的路径。"""

    def __init__(self, quant: int = QUANT):
        self.quant = quant
        self.parts: List[bytes] = []
        self.color: str = ""
        self.state: str = ""
        self.width: float = -1.0
        self.alphas: Set[str] = set()

    def _c(self, value: float) -> bytes:
        return b"%d" % round(value * self.quant)

    def _style(self, color: str, state: str) -> None:
        if state != self.state:
            self.alphas.add(state)
            self.parts.append(b"/%s gs\n" % state.encode("ascii"))
            self.state = state
        if color != self.color:
            r, g, b = rgb(color)
            self.parts.append(b"%s %s %s rg %s %s %s RG\n" % (_num(r), _num(g), _num(b), _num(r), _num(g), _num(b)))
            self.color = color

    def fill(self, cmds: Sequence[Tuple], color: str, state: str) -> None:
        self._style(color, state)
        out: List[bytes] = []
        last: bytes | None = None
        for cmd in cmds:
            if cmd[0] == "c":
                out.append(b" ".join(self._c(v) for v in cmd[1:]) + b" c\n")
                last = None
                continue
            token = self._c(cmd[1]) + b" " + self._c(cmd[2])
            if cmd[0] == "l" and token == last:
                continue
            out.append(token + (b" m\n" if cmd[0] == "m" else b" l\n"))
            last = token
        if len(out) < 2:
            return
        self.parts.append(b"".join(out) + b"h f\n")

    def fill_clipped(
        self, paths: Sequence[Sequence[Tuple]], clips: Sequence[Sequence[Tuple]], color: str, state: str
    ) -> None:
        """依次叠加几条 even-odd 裁剪，再逐条填充。裁剪只在 q/Q 之间生效。"""
        self.parts.append(b"q\n")
        # 裁剪路径本身不画出来：W* 之后跟 n（什么都不画）
        for clip in clips:
            clip_out: List[bytes] = []
            for cmd in clip:
                if cmd[0] == "c":
                    clip_out.append(b" ".join(self._c(v) for v in cmd[1:]) + b" c\n")
                else:
                    clip_out.append(self._c(cmd[1]) + b" " + self._c(cmd[2]) + (b" m\n" if cmd[0] == "m" else b" l\n"))
            self.parts.append(b"".join(clip_out) + b"h W* n\n")
        # q 会把图形状态一起存下来，Q 之后颜色和透明度都要重新设
        self.color = self.state = ""
        for cmds in paths:
            self.fill(cmds, color, state)
        self.parts.append(b"Q\n")
        self.color = self.state = ""

    def data(self) -> bytes:
        return b"".join(self.parts)


def content_stream(
    strokes: Iterable[Dict],
    origin: Tuple[float, float] = (0.0, 0.0),
    matrix: Sequence[float] | None = None,
    quant: int = QUANT,
    dark: bool = False,
) -> Tuple[bytes, Set[str]]:
    """把若干笔迹编成一段 PDF 内容流，返回 ``(未压缩字节, 用到的图形状态名)``，名字见 ``_state``。

    笔迹用的是世界坐标，``origin`` 是这一页左上角在世界里的位置；
    ``matrix`` 则把页面显示坐标（左上原点、y 向下）换算成 PDF 用户坐标，
    顺带处理 /Rotate 和 CropBox 的偏移。``dark``：墨迹在深色的纸上，见 ``is_dark``。
    """
    ox, oy = origin
    writer = _Writer(quant)
    for stroke in strokes:
        points = points_of(stroke)
        if not points:
            continue
        tool = stroke.get("tool", "pen")
        width = float(stroke.get("w", 3.0))
        color = stroke.get("color", "#1b1b1f")
        state = _state(tool, color, dark)
        shift = lambda path: [
            (cmd[0],) + tuple(v - (ox if i % 2 == 0 else oy) for i, v in enumerate(cmd[1:])) for cmd in path
        ]
        paths = ink_paths(points, tool, width, int(stroke.get("cut") or 0), int(stroke.get("tip") or 0))
        if not paths:
            continue  # 荧光笔切碎以后，有的碎段两头一切什么都不剩
        moved = [shift(path) for path in paths]
        chains = stroke.get("m") or []
        if chains:
            # 外框和遮罩都按世界坐标算，最后一起换算到页面上；外框不能先换算一次
            clips = [shift(clip) for clip in mask_clips(chains, _bounds([cmd for path in paths for cmd in path]))]
            writer.fill_clipped(moved, clips, color, state)
        else:
            for path in moved:
                writer.fill(path, color, state)

    body = writer.data()
    if not body:
        return b"", set()
    head = b"q "
    if matrix:
        head += b" ".join(_num(v) for v in matrix) + b" cm "
    scale = _num(1.0 / quant)
    head += b"%s 0 0 %s 0 0 cm\n" % (scale, scale)
    return head + body + b"Q\n", writer.alphas


def nib_path(stroke: Dict) -> Path:
    """笔尖走过的路径 ``(x, y, 半径)``。钢笔、马克笔的曲线会鼓到采样点外面去：走得快、点隔得远的一笔拐弯，
    只看采样点的话，最外侧的墨在导出的图片里被裁掉。"""
    points, tool, width = points_of(stroke), stroke.get("tool"), float(stroke.get("w", 3.0))
    if tool in ("pen", "marker"):
        return pen_path(points, tool, width, int(stroke.get("cut") or 0), int(stroke.get("tip") or 0))
    return [(x, y, width / 2) for x, y, _ in points]


def ink_bounds(stroke: Dict) -> Tuple[float, float, float, float]:
    """一笔笔迹最多画到哪里：笔尖的路径的包围盒往外放一个笔宽，圆头和压感都框得住。"""
    pad = float(stroke.get("w", 3.0))
    xs, ys, _ = zip(*nib_path(stroke))
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def ink_box(stroke: Dict) -> Tuple[float, float, float, float]:
    """比 ``ink_bounds`` 准：按笔尖的形状算。每边多算一个单位，边缘的半透明像素也不会碰到。"""
    path = nib_path(stroke)
    thin = 1.0
    if stroke.get("tool") == "highlighter" and not drawn_shape(points_of(stroke))[1]:
        thin = NIB_THICKNESS  # 荧光笔的笔尖是竖的
    return (
        min(x - r * thin for x, _, r in path) - 1,
        min(y - r for _, y, r in path) - 1,
        max(x + r * thin for x, _, r in path) + 1,
        max(y + r for _, y, r in path) + 1,
    )


class Resource(NamedTuple):
    """内容流里用到的一个 PDF 对象（例如图片）：登记在页面 /Resources 的 ``group``（``/XObject``）里，叫 ``name``。"""

    group: str
    name: str  # 同名的只写一次，名字要带内容的摘要：导出的文件会再导入、再导出，上次的名字还在
    build: Callable[[Any], Any]  # build(writer) 写出这个对象


class Ink(NamedTuple):
    """一页上的内容：未压缩的内容流、用到的图形状态名（``_state``）、要嵌入的字体、别的要登记的对象。"""

    content: bytes
    alphas: Set[str]
    fonts: List[Any]
    objects: Sequence[Resource] = ()


def page_ink(
    strokes: Iterable[Dict],
    origin: Tuple[float, float] = (0.0, 0.0),
    matrix: Sequence[float] | None = None,
    quant: int = QUANT,
    dark: bool = False,
) -> Ink:
    """一页上的内容按先后叠着编成内容流：后写的字压在先画的笔迹上，反过来也一样。

    连着的同一种编成一段，每种怎么编在 ``contentkinds`` 里登记。
    """
    from whiteboard import contentkinds  # noqa: WPS433 - contentkinds 用到本模块

    parts: List[bytes] = []
    alphas: Set[str] = set()
    fonts: List[Any] = []
    objects: List[Resource] = []
    for export, group in groupby(strokes, key=contentkinds.export_of):
        done = export.draw(list(group), origin=origin, matrix=matrix, quant=quant, dark=dark)
        parts.append(done.content)
        alphas |= done.alphas
        fonts.extend(done.fonts)
        objects.extend(done.objects)
    return Ink(b"".join(parts), alphas, fonts, objects)


def add_resources(writer, resources, ink: Ink) -> None:
    """把 ``ink`` 用到的透明度、字体和别的对象登记进页面的 /Resources（pypdf 对象），已有的同名项不动。"""
    from pypdf.generic import DictionaryObject, FloatObject, NameObject  # noqa: WPS433

    from whiteboard import textpdf  # noqa: WPS433

    def sub(key: str):
        value = resources.get(NameObject(key))
        if value is None:
            value = DictionaryObject()
            resources[NameObject(key)] = value
        return value.get_object()

    if ink.alphas:
        states = sub("/ExtGState")
        for key in sorted(ink.alphas):
            name = NameObject("/" + key)
            if name in states:
                continue
            state = DictionaryObject()
            state[NameObject("/Type")] = NameObject("/ExtGState")
            state[NameObject("/ca")] = FloatObject(int(key[3:]) / 100.0)
            state[NameObject("/CA")] = FloatObject(int(key[3:]) / 100.0)
            state[NameObject("/BM")] = NameObject(_BLEND[key[2]])
            states[name] = writer._add_object(state)
    if ink.fonts:
        fonts = sub("/Font")
        for font in ink.fonts:
            if NameObject(font.name) not in fonts:  # 同名就是同一份子集
                fonts[NameObject(font.name)] = textpdf.font_object(writer, font)
    for item in ink.objects:
        group = sub(item.group)
        if NameObject(item.name) not in group:
            group[NameObject(item.name)] = item.build(writer)


def inherited(page, key: str, depth: int = 32):
    """取页面属性，顺着 /Parent 往上找。

    /Rotate、/MediaBox、/CropBox 都是可继承属性，pypdf 的 ``page.rotation`` 和
    ``page.cropbox`` 只看页面自己那一层，写在 Pages 节点上的值会被漏掉，
    漏掉就会让笔迹落到旋转前的坐标上。
    """
    node = page
    for _ in range(depth):
        if node is None:
            break
        value = node.get(key)
        if value is not None:
            return value.get_object() if hasattr(value, "get_object") else value
        parent = node.get("/Parent")
        node = parent.get_object() if parent is not None else None
    return None


# 页面没写 /MediaBox、或者写得不能用时的大小：Letter，和 pdfium 一样
DEFAULT_BOX = (0.0, 0.0, 612.0, 792.0)


def _number(value: Any) -> float:
    """页面框里的一个数；不是数的（名字、字符串、空）和 pdfium 一样当 0。"""
    from pypdf.generic import FloatObject, NumberObject  # noqa: WPS433

    value = value.get_object() if hasattr(value, "get_object") else value
    return float(value) if isinstance(value, (NumberObject, FloatObject, int, float)) else 0.0


def _box(page, key: str) -> Tuple[float, float, float, float] | None:
    """页面自己的或继承来的一个页面框，理成 ``(左, 下, 右, 上)``；没有、不是四个数、或者是空的都返回 None。

    规范允许四个数写任意一对对角，所以左右、上下反着写也是同一个框。
    """
    from pypdf.generic import ArrayObject  # noqa: WPS433

    value = inherited(page, key)
    if not isinstance(value, ArrayObject) or len(value) != 4:
        return None
    x0, y0, x1, y1 = (_number(value[i]) for i in range(4))
    left, right = min(x0, x1), max(x0, x1)
    bottom, top = min(y0, y1), max(y0, y1)
    return (left, bottom, right, top) if left < right and bottom < top else None


def usable_size(width: float, height: float) -> bool:
    """这样大小的页面放得进白板（``models.sanitize_doc`` 只收取整到两位小数后大于 0、小于 1e6 的）。"""
    return 0.01 <= width < 1e6 and 0.01 <= height < 1e6


def page_box(page) -> Tuple[Tuple[float, float, float, float], bool]:
    """屏幕上看到的是页面的哪一块：``((左, 下, 右, 上), 是不是我们改过的)``，PDF 用户坐标。

    屏幕上的页面由 pdfium 画，这里照它的规则（``CPDF_Page::UpdateDimensions``）：CropBox 和 MediaBox
    重叠的那一块；CropBox 用不了就是整个 MediaBox，MediaBox 用不了就当 Letter。
    /UserUnit 不看，pdfium 也不看。``tests/test_export_odd_pages.py`` 拿随机写坏的页面和 pdfium 逐个对。

    按这个规则什么都看不到的页（CropBox 整个在 MediaBox 外面），或者大得没法放的页，和别的阅读器一样
    改成显示整个 MediaBox，再不行就是 Letter。屏幕那边在 ``docworker.open_page`` 里做同样的事。
    """
    media = _box(page, "/MediaBox") or DEFAULT_BOX
    crop = _box(page, "/CropBox") or media
    box = (max(media[0], crop[0]), max(media[1], crop[1]), min(media[2], crop[2]), min(media[3], crop[3]))
    for candidate in (box, media):
        if usable_size(candidate[2] - candidate[0], candidate[3] - candidate[1]):
            return candidate, candidate is not box
    return DEFAULT_BOX, True


def page_rotation(page) -> int:
    """页面顺时针转多少度（0、90、180、270）。不是 90 的倍数时往 0 取整，和 pdfium 一样。"""
    from pypdf.generic import FloatObject, NumberObject  # noqa: WPS433

    value = inherited(page, "/Rotate")
    if not isinstance(value, (NumberObject, FloatObject, int, float)):
        return 0  # 没写，或者写的不是数
    quarters = abs(int(value)) // 90 % 4
    return (quarters if value > 0 else -quarters) % 4 * 90


def page_geometry(page) -> Tuple[List[float], float, float]:
    """页面的 ``(cm 矩阵, 显示宽, 显示高)``：页面框怎么写都和屏幕上一致，见 :func:`page_box`。

    以前直接用 pypdf 读出的 CropBox：反着写时宽高是负数，空的或者伸到 MediaBox 外面时
    和屏幕上的页面不是一个大小，笔迹落到页面外面或者错位，而且不报错。
    """
    from pypdf.generic import RectangleObject  # 局部导入：没装 pypdf 时其余功能照常

    return page_matrix(page_rotation(page), RectangleObject(page_box(page)[0]))


def page_matrix(rotation: int, box) -> Tuple[List[float], float, float]:
    """页面显示坐标（左上原点、y 向下）→ PDF 用户坐标的 cm 矩阵。

    返回 ``(matrix, 显示宽, 显示高)``；``box`` 是 pypdf 的 CropBox / MediaBox。
    """
    left, bottom = float(box.left), float(box.bottom)
    width, height = float(box.width), float(box.height)
    rotation = int(rotation or 0) % 360
    if rotation == 90:
        matrix = [0.0, 1.0, 1.0, 0.0, left, bottom]
        shown = (height, width)
    elif rotation == 180:
        matrix = [-1.0, 0.0, 0.0, 1.0, left + width, bottom]
        shown = (width, height)
    elif rotation == 270:
        matrix = [0.0, -1.0, -1.0, 0.0, left + width, bottom + height]
        shown = (height, width)
    else:
        matrix = [1.0, 0.0, 0.0, -1.0, left, bottom + height]
        shown = (width, height)
    return matrix, shown[0], shown[1]


def flate(data: bytes) -> bytes:
    # 级别 6 而不是 9：笔迹内容流重复很多，9 级要慢十倍，只小 1～2%
    # （一万笔的内容流 16 MB，6 级 0.46 s / 1884 KB，9 级 4.4 s / 1858 KB）
    return zlib.compress(data, 6)
