"""PDF 页面上的答题横线（docs/backlog/024-form-field-detection.md「答题横线」）。

拿「文字」点一条横线，字就坐在线上。这里从页面里找出可以坐的横线：画出来的线、一条路径画的虚线和点线、
细长的实心矩形、一串下划线符号或者句点。认不准就当没有，和点空白处一样，所以宁可少认。

不算的：表格和方框的边（有竖线碰着）、字下面的线（下划线、标题下面的线、表格里分行的线）、太短的（分数线）、
挤在一起的（条形码、双线）。

坐标都是屏幕上看到的页面（pt，从左上角量，y 朝下），旋转、裁剪都算进去了。
路径由 docworker._strokes 读（pdfium 只在那里用），这里只做计算。
"""

from __future__ import annotations

from bisect import bisect_left
from typing import Iterable, List, NamedTuple, Optional, Sequence, Tuple

Matrix = Tuple[float, float, float, float, float, float]

MAX_SEGMENTS = 60000  # 路径比这还多的是图纸、地图，不找线（数一遍就要好几秒）
MAX_DEPTH = 8  # 表单（Form XObject）套这么多层就不再往里看
THIN = 2.0  # 线最粗这么多（pt）
LEVEL = 0.6  # 差这么点高低还是同一条线
MIN_LENGTH = 24.0  # 比这短的不当成横线：分数线、着重号、字里的横
SAME_END = 3.0  # 一排横线的两端差这么多以内算对齐
SAME_GAP = 1.0  # 一排横线的间隔差这么多以内算相同
MIN_GAP = 8.0  # 间隔比这小的是双线、底纹
CROWDED = 5.0  # 两条线离得比这近，中间写不下字
MAX_GAP = 72.0  # 间隔比这大的各算各的
MAX_RULES = 2000
HEADER = 0.08  # 页眉页脚占页高这么多，里面单独一条很长的线是装饰


class Piece(NamedTuple):
    """横线的一小段（竖线也用它，x、y 对调）。"""

    start: float
    end: float
    at: float
    reach: float  # 离下一段这么远以内，还连成一条线


class Drawn(NamedTuple):
    across: List[Piece]
    down: List[Piece]


NOTHING = Drawn([], [])


def times(inner: Matrix, outer: Matrix) -> Matrix:
    a, b, c, d, e, f = inner
    A, B, C, D, E, F = outer
    return a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F


def _reach(length: float) -> float:
    """虚线、点线的一小段后面，隔多远还是同一条线。长的一段是实线，断开了就是两条。"""
    return max(4.0, min(8.0, 2.5 * length)) if length < 12 else 1.5


def add(out: Drawn, shape: Sequence[Tuple[float, float]], filled: bool, lined: bool, curved: bool) -> None:
    """一条子路径：整个是一条细线，或者用细线描的框、折线。"""
    if not shape:
        return
    xs, ys = [x for x, _ in shape], [y for _, y in shape]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if (y1 - y0 <= THIN and (filled or lined)) and (len(shape) > 1 or lined):
        out.across.append(Piece(x0, x1, (y0 + y1) / 2, _reach(x1 - x0)))
        if x1 - x0 > THIN:
            return
    if x1 - x0 <= THIN and (filled or lined):
        out.down.append(Piece(y0, y1, (x0 + x1) / 2, _reach(y1 - y0)))
        return
    if not lined or curved:
        return
    for (ax, ay), (bx, by) in zip(shape, shape[1:]):
        if abs(ay - by) <= LEVEL and abs(ax - bx) > THIN:
            out.across.append(Piece(min(ax, bx), max(ax, bx), (ay + by) / 2, 1.5))
        elif abs(ax - bx) <= LEVEL and abs(ay - by) > THIN:
            out.down.append(Piece(min(ay, by), max(ay, by), (ax + bx) / 2, 1.5))


def _joined(pieces: Iterable[Piece]) -> List[Tuple[float, float, float]]:
    """把一小段一小段接成线：``(起, 止, 在哪)``。"""
    out: List[Tuple[float, float, float]] = []
    level: List[Piece] = []

    def close() -> None:
        level.sort()
        start = end = None
        reach = 0.0
        ats: List[float] = []
        for piece in level:
            if start is not None and piece.start - end <= max(reach, piece.reach if piece.reach > 1.5 else 0):
                end, reach = max(end, piece.end), piece.reach
                ats.append(piece.at)
                continue
            if start is not None:
                out.append((start, end, sum(ats) / len(ats)))
            start, end, reach, ats = piece.start, piece.end, piece.reach, [piece.at]
        if start is not None:
            out.append((start, end, sum(ats) / len(ats)))

    for piece in sorted(pieces, key=lambda one: one.at):
        if level and piece.at - level[0].at > LEVEL:
            close()
            level = []
        level.append(piece)
    close()
    return out


def _roomy(lines: Sequence[Tuple[float, float, float]]) -> List[Tuple[float, float, float]]:
    """去掉挤在一起的：上面或者下面紧挨着另一条线。``lines`` 从上到下排好。"""
    crowded = set()
    for i, (start, end, y) in enumerate(lines):
        for j in range(i + 1, len(lines)):
            other = lines[j]
            if other[2] - y >= CROWDED:
                break
            if min(end, other[1]) > max(start, other[0]):
                crowded |= {i, j}
    return [line for i, line in enumerate(lines) if i not in crowded]


class Rule(NamedTuple):
    start: float
    end: float
    y: float
    begun: bool  # 最左边印着几个字（「解：」），后面空着
    heads: bool  # 紧挨着下面是一行差不多一样长的字：表格的头一条线、脚注上面的线


def _rule(line: Tuple[float, float, float], words: Sequence[Sequence[float]]) -> Optional[Rule]:
    """这条线上能不能写字；线上已经有字（紧挨在上面，或者线从字中间穿过）就返回 None。"""
    start, end, y = line
    length = end - start
    begun, below = False, 0.0
    for left, right, base, size, *_ in words:
        over = min(end, right) - max(start, left)
        if over <= 0.3 * size:  # 标签写在线的左边，只搭上一点点
            continue
        if -0.75 * size <= y - base <= 1.1 * size:
            if left > start + 0.1 * length or over > 0.2 * length:
                return None
            begun = True
        elif -1.7 * size <= y - base < 0:
            below += over
    return Rule(start, end, y, begun, below > 0.5 * length)


def find(
    strokes: Drawn,
    blanks: Sequence[Tuple[float, float, float, float]],
    words: Sequence[Sequence[float]],
    page: Tuple[float, float],
) -> List[List[float]]:
    """可以坐字的横线：``[左, 右, y, y, ...]``，两端对齐、间隔相同的几条是一项，单独一条也是一项。

    ``blanks``：下划线符号、连成串的点 ``(左, 右, 画在哪个 y, 字号)``；``words``：别的字，每段 ``[左, 右, 基线, 字号, ...]``；
    ``page``：页面的宽和高。"""
    down = sorted((x, top, bottom) for top, bottom, x in _joined(strokes.down) if bottom - top >= 4)
    edges = [x for x, _, _ in down]
    lines = _joined([*strokes.across, *(Piece(x0, x1, y, 0.7 * size) for x0, x1, y, size in blanks)])
    lines = _roomy([line for line in lines if line[1] - line[0] >= MIN_LENGTH])
    free: List[Rule] = []
    ordered = sorted(words, key=lambda word: word[2])
    bases = [word[2] for word in ordered]
    tallest = max((word[3] for word in words), default=0.0)
    for start, end, y in lines:
        near = down[bisect_left(edges, start - THIN) : bisect_left(edges, end + THIN)]
        if any(top - THIN <= y <= bottom + THIN for _, top, bottom in near):
            continue  # 表格、方框、坐标轴
        beside = ordered[bisect_left(bases, y - 1.1 * tallest) : bisect_left(bases, y + 1.7 * tallest + 0.01)]
        rule = _rule((start, end, y), beside)
        if rule:
            free.append(rule)
    width, height = page
    rows = [
        row
        for row in _rows(free)
        if len(row) > 3 or row[1] - row[0] < width / 2 or HEADER * height < row[2] < (1 - HEADER) * height
    ]
    return [[round(value, 2) for value in row] for row in rows[:MAX_RULES]]


def _split_uneven(rows: Sequence[List[Rule]]) -> List[List[Rule]]:
    """只有两条的不一定是一排：紧挨着还有一样长、间隔却不同的线，就是几条间隔不匀的线，各算各的。"""
    out: List[List[Rule]] = []
    for row in rows:
        near = (
            other is not row
            and abs(other[0].start - row[0].start) <= SAME_END
            and abs(other[0].end - row[0].end) <= SAME_END
            and any(0 < abs(a.y - b.y) < 2 * (row[-1].y - row[0].y) for a in row for b in other)
            for other in rows
        )
        out += [[line] for line in row] if len(row) == 2 and any(near) else [row]
    return out


def _rows(lines: Sequence[Rule]) -> List[List[float]]:
    rows: List[List[Rule]] = []
    still: List[List[Rule]] = []  # 还可能往下接的
    for line in sorted(lines, key=lambda one: one.y):
        for i, row in enumerate(still):
            if abs(row[0].start - line.start) > SAME_END or abs(row[0].end - line.end) > SAME_END:
                continue
            gap = line.y - row[-1].y
            usual = (row[-1].y - row[0].y) / (len(row) - 1) if len(row) > 1 else gap
            follows = MIN_GAP <= gap <= MAX_GAP and not line.begun
            if follows and abs(gap - usual) < SAME_GAP:
                row.append(line)
            elif follows and len(row) == 2 and gap < usual:
                rows.append(row[:1])  # 头一条离得远，后面这两条才是一排
                still[i] = [row[1], line]
            else:
                rows.append(row)
                still[i] = [line]
            break
        else:
            still.append([line])
    out = []
    for row in _split_uneven(rows + still):
        if row[0].begun and len(row) < 3:  # 单独一条、左边有字的，多半是标题下面的线
            row = row[1:]
        if len(row) == 1 and row[0].heads:
            continue
        if row:
            sides = [sum(line[side] for line in row) / len(row) for side in (0, 1)]
            out.append([*sides, *(line.y for line in row)])
    return out
