"""把白板笔迹写成 PDF 内容流。

导出 PDF 时不重排原文件：新内容流以 ``/Contents`` 数组的形式追加在原有
内容流后面，原始那几个流对象一个字节都不动，所以体积基本只增加笔迹本身。

笔迹的编码方式经过测量后定成这样（详见 docs/format.md）：

* 用笔画的全部采样点算轮廓，和屏幕上一样。以前先做一次 Ramer–Douglas–Peucker
  抽稀省体积，但轮廓是按点一路平滑出来的，少了点整条线就往弯的内侧收、收尾的
  急弯短一截，最多偏出三十个单位（用户 2026-12-06 反馈导出和屏幕对不上）。抽稀
  轮廓本身也不行：轮廓点是二次贝塞尔的控制点，删掉一个曲线就变形。不抽稀体积大
  一半，每笔也就一千字节上下；
* 坐标按 1/4 pt 取整，靠 ``cm`` 缩放回去，整数比小数好压得多；
* 每一笔都是「一次填充闭合轮廓」，和屏幕上的画法逐段对应：两侧是穿过中点的
  曲线，笔尖是半圆。一次填充还顺带解决了半透明笔重叠处变深的问题。

结果是每笔几百字节，和自家 .wbz 的矢量存储在同一量级。
"""

from __future__ import annotations

import math
import re
import zlib
from typing import Any, Dict, Iterable, List, NamedTuple, Sequence, Set, Tuple

from whiteboard import freehand

# 与前端 stroke.js 的 TOOLS 保持一致。这里只取透明度：笔宽在落笔时就已经
# 乘过工具倍数了（input.js 里 `w: tool.width * scale`），再乘一次就会粗一大圈。
ALPHA = {"pen": 1.0, "marker": 1.0, "highlighter": 0.3}

QUANT = 4  # 坐标网格：1/4 pt


# perfect-freehand 的两个默认值，必须和 stroke.js 的 OUTLINE_SMOOTHING /
# OUTLINE_STREAMLINE 一致。
OUTLINE_SMOOTHING = 0.5
OUTLINE_STREAMLINE = 0.5
# 起笔处先丢掉多长一段（世界单位）。必须和 stroke.js 的 START_NOISE 一致。
START_NOISE = 1.0
# 送进 perfect-freehand 之前把坐标放大这么多倍，出来再缩回去。它里面有一个写死的
# 绝对常数 END_NOISE_THRESHOLD = 3（末端三个单位之内的轮廓点一律跳过），在我们的
# 世界坐标里那差不多是 13 宽的笔的半个半径，笔画末尾会先细一下再鼓个球。放大之后
# 它相当于 0.3 个世界单位。必须和 stroke.js 的 INK_SCALE 一致。
INK_SCALE = 10.0


# 压感曲线的三个常数，必须和 stroke.js 里的 PEN_KNEE / PEN_FLOOR / PEN_GAMMA 一致，
# 那边有为什么这么取的说明；tests/test_docs.py 会把两边对起来。
PEN_KNEE = 0.05
PEN_FLOOR = 0.2
PEN_GAMMA = 1.2


def pen_force(pressure: float) -> float:
    """压感读数展开成 0～1 的力度，公式与 stroke.js 的 penForce 相同。"""
    p = 0.0 if pressure < 0 else (1.0 if pressure > 1 else pressure)
    return p * (1 + PEN_KNEE) / (p + PEN_KNEE)


def radius(tool: str, width: float, pressure: float) -> float:
    """单点半径，公式与 stroke.js 的 strokeRadius 相同。"""
    half = max(0.3, width / 2)
    if tool != "pen":
        return half
    return half * (PEN_FLOOR + (1 - PEN_FLOOR) * pen_force(pressure) ** PEN_GAMMA)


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


def outline_points(
    points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0
) -> List[Tuple[float, float]]:
    """笔画的轮廓点列，和 stroke.js 的 strokeOutline 一样；两边都对着 tests/fixtures/outlines/ 的标准样例测。"""
    half = max(width, 0.6)
    pts = [(x * INK_SCALE, y * INK_SCALE, radius(tool, width, pr) / max(width, 1e-6)) for x, y, pr in points]
    outline = freehand.get_stroke(
        pts,
        size=half * INK_SCALE,
        thinning=1.0,
        smoothing=OUTLINE_SMOOTHING,
        streamline=OUTLINE_STREAMLINE,
        cap_start=not cut & 1,
        cap_end=not cut & 2,
        last=True,
        start_noise=START_NOISE * INK_SCALE,
    )
    return [(x / INK_SCALE, y / INK_SCALE) for x, y in outline]


def outline_path(points: Sequence[Tuple[float, float, float]], tool: str, width: float, cut: int = 0):
    """笔画的形状，和 stroke.js 的 buildPath 画同一个东西。

    返回一串路径指令：``('m', x, y)`` / ``('l', x, y)`` /
    ``('c', x1, y1, x2, y2, x, y)``，按 nonzero 填充。

    轮廓点由 perfect-freehand 生成（``whiteboard/freehand.py`` 是它的移植，屏幕那边
    用的是原版），再按 README 里那条 ``Q`` + ``T`` 画成闭合回路：二次贝塞尔穿过相邻
    两点的中点，顶点当控制点。PDF 没有二次贝塞尔，按 ``C1 = P0 + 2/3(Q-P0)``、
    ``C2 = P2 + 2/3(Q-P2)`` 精确升成三次。

    ``cut`` 的两位是像素橡皮切出来的平口，对应 perfect-freehand 的 ``start.cap`` /
    ``end.cap``——不画圆帽，留下直边。

    自己写过的两版已经删掉了：先是两侧各算一条斜接偏移线接成闭合回路（采样比笔粗密
    的时候内侧偏移点折回去自交，nonzero 下破白洞），后来改成相邻两点的两圆凸包逐段
    求并（白洞没有了，但中心线还是折线，笔走得快时一眼能看出是直线拼的）。
    """
    if not points:
        return []
    return quad_commands(outline_points(points, tool, width, cut))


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


class _Writer:
    """按 1/QUANT pt 的网格输出整数坐标的路径。"""

    def __init__(self, quant: int = QUANT):
        self.quant = quant
        self.parts: List[bytes] = []
        self.color: str = ""
        self.alpha: float = -1.0
        self.width: float = -1.0
        self.alphas: Set[int] = set()

    def _c(self, value: float) -> bytes:
        return b"%d" % round(value * self.quant)

    def _style(self, color: str, alpha: float) -> None:
        if alpha != self.alpha:
            key = round(alpha * 100)
            self.alphas.add(key)
            self.parts.append(b"/WBa%d gs\n" % key)
            self.alpha = alpha
        if color != self.color:
            r, g, b = rgb(color)
            self.parts.append(b"%s %s %s rg %s %s %s RG\n" % (_num(r), _num(g), _num(b), _num(r), _num(g), _num(b)))
            self.color = color

    def fill(self, cmds: Sequence[Tuple], color: str, alpha: float) -> None:
        self._style(color, alpha)
        out: List[bytes] = []
        last: bytes | None = None
        for cmd in cmds:
            if cmd[0] == "c":
                out.append(b" ".join(self._c(v) for v in cmd[1:]) + b" c\n")
                last = None
                continue
            token = self._c(cmd[1]) + b" " + self._c(cmd[2])
            if token == last:
                continue
            out.append(token + (b" m\n" if cmd[0] == "m" else b" l\n"))
            last = token
        if len(out) < 2:
            return
        self.parts.append(b"".join(out) + b"h f\n")

    def fill_clipped(self, cmds: Sequence[Tuple], clips: Sequence[Sequence[Tuple]], color: str, alpha: float) -> None:
        """依次叠加几条 even-odd 裁剪，再填充。裁剪只在 q/Q 之间生效。"""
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
        self.color = ""
        self.alpha = -1.0
        self.fill(cmds, color, alpha)
        self.parts.append(b"Q\n")
        self.color = ""
        self.alpha = -1.0

    def data(self) -> bytes:
        return b"".join(self.parts)


def content_stream(
    strokes: Iterable[Dict],
    origin: Tuple[float, float] = (0.0, 0.0),
    matrix: Sequence[float] | None = None,
    quant: int = QUANT,
) -> Tuple[bytes, Set[int]]:
    """把若干笔画编成一段 PDF 内容流，返回 ``(未压缩字节, 用到的透明度)``。

    笔迹用的是世界坐标，``origin`` 是这一页左上角在世界里的位置；
    ``matrix`` 则把页面显示坐标（左上原点、y 向下）换算成 PDF 用户坐标，
    顺带处理 /Rotate 和 CropBox 的偏移。
    """
    ox, oy = origin
    writer = _Writer(quant)
    for stroke in strokes:
        if stroke.get("tool") == "text":
            continue  # 文字框另外写成文字（textpdf），不是笔迹轮廓
        points = points_of(stroke)
        if not points:
            continue
        tool = stroke.get("tool", "pen")
        alpha = ALPHA.get(tool, 1.0)
        width = float(stroke.get("w", 3.0))
        color = stroke.get("color", "#1b1b1f")
        shift = lambda path: [
            (cmd[0],) + tuple(v - (ox if i % 2 == 0 else oy) for i, v in enumerate(cmd[1:])) for cmd in path
        ]
        outline = outline_path(points, tool, width, int(stroke.get("cut") or 0))
        cmds = shift(outline)
        chains = stroke.get("m") or []
        if chains:
            # 外框和遮罩都按世界坐标算，最后一起换算到页面上；外框不能先换算一次
            clips = [shift(clip) for clip in mask_clips(chains, _bounds(outline))]
            writer.fill_clipped(cmds, clips, color, alpha)
        else:
            writer.fill(cmds, color, alpha)

    body = writer.data()
    if not body:
        return b"", set()
    head = b"q "
    if matrix:
        head += b" ".join(_num(v) for v in matrix) + b" cm "
    scale = _num(1.0 / quant)
    head += b"%s 0 0 %s 0 0 cm\n" % (scale, scale)
    return head + body + b"Q\n", writer.alphas


class Ink(NamedTuple):
    """一页上的笔迹和文字：未压缩的内容流、用到的透明度、要嵌入的字体。"""

    content: bytes
    alphas: Set[int]
    fonts: List[Any]


def page_ink(
    strokes: Iterable[Dict],
    origin: Tuple[float, float] = (0.0, 0.0),
    matrix: Sequence[float] | None = None,
    quant: int = QUANT,
) -> Ink:
    """笔迹和文字框一起编成内容流，按笔画的先后叠：后写的字压在先画的笔迹上，反过来也一样。

    笔迹走 ``content_stream``，文字走 ``textpdf.text_content``；连着的同一类笔画编成一段。
    """
    from whiteboard import textpdf  # noqa: WPS433 - textpdf 用到本模块的 flate

    groups: List[Tuple[bool, List[Dict]]] = []
    for stroke in strokes:
        text = stroke.get("tool") == "text"
        if groups and groups[-1][0] == text:
            groups[-1][1].append(stroke)
        else:
            groups.append((text, [stroke]))
    parts: List[bytes] = []
    alphas: Set[int] = set()
    fonts: List[Any] = []
    for text, group in groups:
        if text:
            result = textpdf.text_content(group, origin=origin, matrix=matrix)
            parts.append(result.content)
            fonts.extend(result.fonts)
        else:
            raw, used = content_stream(group, origin=origin, matrix=matrix, quant=quant)
            parts.append(raw)
            alphas |= used
    return Ink(b"".join(parts), alphas, fonts)


def add_resources(writer, resources, ink: Ink) -> None:
    """把 ``ink`` 用到的透明度和字体登记进页面的 /Resources（pypdf 对象），已有的同名项不动。"""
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
        for alpha in sorted(ink.alphas):
            name = NameObject("/WBa%d" % alpha)
            if name in states:
                continue
            state = DictionaryObject()
            state[NameObject("/Type")] = NameObject("/ExtGState")
            state[NameObject("/ca")] = FloatObject(alpha / 100.0)
            state[NameObject("/CA")] = FloatObject(alpha / 100.0)
            states[name] = writer._add_object(state)
    if ink.fonts:
        fonts = sub("/Font")
        for font in ink.fonts:
            if NameObject(font.name) not in fonts:  # 同名就是同一份子集
                fonts[NameObject(font.name)] = textpdf.font_object(writer, font)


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
    改成显示整个 MediaBox，再不行就是 Letter。屏幕那边在 ``docs.open_page`` 里做同样的事。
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


# 内容流里要看的记号：字符串、注释、十六进制串、数组和字典的括号，以及单独成词的 q、Q、BI 和画路径的操作符。
# 词的边界照 pdfium 的字符表：0x80 和 0xFF 也算空白；前面是 / 的是名字，不是操作符
_BREAK = rb"\x00\t\n\x0c\r \x80\xff()<>\[\]{}%"
_MARK = re.compile(
    rb"<<|>>|[(%<\[\]]|(?<![^" + _BREAK + rb"])(?:q|Q|BI|re|[mlcvyh]|W\*?|[fbB]\*?|[FSsn])(?![^/" + _BREAK + rb"])"
)
_LINE_END = re.compile(rb"[\r\n]")
_STRING_MARK = re.compile(rb"\\.|[()]", re.S)
# 画路径的操作符；画了一半（还没有 f、S、n 这些收尾的）时，后面接着画的东西会和它连成一条
_PATH = {b"m", b"l", b"c", b"v", b"y", b"h", b"re", b"W", b"W*"}


def unclosed_states(content: bytes) -> int | None:
    """这段内容流结束时还有几个 ``q`` 没有 ``Q``。说不准、或者光补 ``Q`` 收不干净时返回 None。

    返回 None 的：多出来的 ``Q``；内嵌图片（里面是二进制，哪里结束要解码才知道）；没写完的字符串、
    数组、路径和注释。只有肯定收得干净的才返回数字，所以宁可多返回 None：那时把原内容整个包起来
    （``docs.export_pdf``），一定是对的，只是多一层。
    """
    depth = pos = 0
    closers: List[bytes] = []
    path_open = False
    while True:
        mark = _MARK.search(content, pos)
        if mark is None:
            break
        token, pos = mark.group(), mark.end()
        if token == b"(":
            level = 1
            while level:
                paren = _STRING_MARK.search(content, pos)
                if paren is None:
                    return None
                pos = paren.end()
                level += {b"(": 1, b")": -1}.get(paren.group(), 0)
        elif token == b"%":
            end = _LINE_END.search(content, pos)
            if end is None:
                return None
            pos = end.end()
        elif token == b"<":
            pos = content.find(b">", pos) + 1
            if not pos:
                return None
        elif token in (b"[", b"<<"):
            closers.append(b"]" if token == b"[" else b">>")
        elif token in (b"]", b">>"):
            if not closers or closers.pop() != token:
                return None
        elif token == b"BI" or closers:
            return None
        else:
            if token in (b"q", b"Q"):
                depth += 1 if token == b"q" else -1
            else:
                path_open = token in _PATH
        if depth < 0:
            return None
    return None if closers or path_open else depth


def flate(data: bytes) -> bytes:
    # 级别 6 而不是 9：笔迹内容流重复很多，9 级要慢十倍，只小 1～2%
    # （一万笔的内容流 16 MB，6 级 0.46 s / 1884 KB，9 级 4.4 s / 1858 KB）
    return zlib.compress(data, 6)
