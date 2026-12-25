"""写出给 main.swift 和 compare.html 画的一组笔迹（JSON）：python3 tools/pencilkit/specs.py > specs.json

每点是 [x, y, 宽, 高, 不透明度, 力度, 方向, 倾角]，和 PKStrokePoint 的字段一一对应。``hand`` 里的是笔的采样
[x, y, 力度 0～1]，当成 Pencil 的触摸送给 PKCanvasView，粗细由苹果自己按力度算。
"""

import json
import math
import random

BLACK, YELLOW, BLUE, RED = [0, 0, 0], [0.996, 0.816, 0.192], [0.082, 0.494, 0.98], [1, 0.23, 0.19]
INKS = ["pen", "marker", "pencil", "monoline", "fountainPen"]


def path(points, w, h=None, width=None, az=0.8, alt=1.0, opacity=1.0, force=1.0):
    """points 是折线的顶点：每 2 个单位取一点。``width(u)`` 给沿途的粗细倍数。"""
    dense = []
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        n = max(1, round(math.hypot(bx - ax, by - ay) / 2))
        dense += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    dense.append(points[-1])
    out = []
    for i, (x, y) in enumerate(dense):
        k = width(i / max(1, len(dense) - 1)) if width else 1
        out.append([x, y, w * k, (h or w) * k, opacity, force, az, alt])
    return out


def curve(n=120):
    return [(20 + 260 * i / n, 60 + 34 * math.sin(i / n * 4 * math.pi)) for i in range(n + 1)]


def written(points):
    """拿手写的样子：每 1/120 秒一个点，往下重、往上轻，起笔收笔轻，位置带一点抖动。每点是 [x, y, 力度 0～1]。"""
    rng = random.Random(7)
    out = []
    force = 0.12
    for i, (x, y) in enumerate(points):
        down = y - points[i - 1][1] if i else 0
        left = len(points) - 1 - i
        want = min(0.37 + 0.07 * max(-2.5, min(2.5, down)), 0.1 + 0.08 * i, 0.08 + 0.07 * left)
        force += (want - force) * 0.4 + rng.uniform(-0.012, 0.012)
        out.append((x + rng.uniform(-0.3, 0.3), y + rng.uniform(-0.3, 0.3), max(0.02, force)))
    return out


def loops():
    """连着的几个圈，像写 lelel。"""
    out = []
    for i in range(170):
        t = i / 170 * 5 * 2 * math.pi
        tall = 32 if int(t / (2 * math.pi)) % 2 == 0 else 16
        out.append((30 + 7.4 * t + 15 * math.sin(t), 82 - tall * (1 - math.cos(t))))
    return out


def letters():
    """不连的几笔：一竖、一个弯、一个圆、一撇一捺、一个点。"""
    ring = [(150 - 20 * math.cos(i / 6.5 - 1.2), 56 - 22 * math.sin(i / 6.5 - 1.2)) for i in range(44)]
    return [
        written([(30 - i * 0.15, 14 + 1.9 * i) for i in range(38)]),
        written([(50 + 20 * math.sin(i / 11) + i * 0.7, 26 + 1.4 * i) for i in range(42)]),
        written(ring),
        written([(222 - 1.3 * i, 20 + 1.7 * i + i * i * 0.01) for i in range(34)]),
        written([(198 + 1.6 * i, 30 + 1.6 * i) for i in range(32)]),
        [(268, 80, 0.12), (268.3, 80.2, 0.3), (268.4, 80.4, 0.34), (268.5, 80.4, 0.2)],
    ]


def ends():
    """量两头用的几条直线，不抖：力度一直不变的轻、中、重，慢慢抬起来的，抬得快的。"""
    n = 100

    def line(y, force):
        return [(20 + 2 * i, y, force(i)) for i in range(n + 1)]

    return [
        line(12, lambda i: 0.15),
        line(30, lambda i: 0.35),
        line(48, lambda i: 0.6),
        line(66, lambda i: min(0.35, 0.05 + 0.05 * i, 0.02 + 0.04 * (n - i))),
        line(84, lambda i: 0.35 if 2 <= i <= n - 2 else 0.1),
    ]


def main():
    specs = []

    def add(name, ink, color, width, strokes, rect, **extra):
        specs.append(
            {"name": name, "ink": ink, "color": color, "width": width, "strokes": strokes, "rect": rect, **extra}
        )

    for ink in INKS:
        color = YELLOW if ink == "marker" else BLACK
        w, h = (8, 24) if ink == "marker" else (10, 10)
        kw = {"w": w, "h": h}
        add(f"{ink}-line", ink, color, w, [path([(30, 40), (270, 40)], **kw)], [0, 0, 300, 80])
        add(f"{ink}-curve", ink, color, w, [path(curve(), **kw)], [0, 0, 300, 120])
        add(
            f"{ink}-turns",
            ink,
            color,
            w,
            [path([(30, 90), (80, 25), (110, 95), (135, 30), (270, 34), (180, 60), (270, 90)], **kw)],
            [0, 0, 300, 120],
        )
        add(
            f"{ink}-taper",
            ink,
            color,
            w,
            [path([(30, 40), (270, 40)], width=lambda u: 0.15 + 0.85 * math.sin(math.pi * u), **kw)],
            [0, 0, 300, 80],
        )
        add(
            f"{ink}-overlap",
            ink,
            color,
            w,
            [
                path([(30, 40), (270, 40)], **kw),
                path([(150, 10), (150, 70)], **kw),
                path([(200, 20), (240, 60), (200, 60), (240, 20)], **kw),
            ],
            [0, 0, 300, 80],
        )
        add(f"{ink}-dot", ink, color, w, [path([(40, 40), (40.2, 40)], **kw)], [0, 0, 80, 80])
        add(f"{ink}-dark", ink, color, w, [path([(30, 40), (270, 40)], **kw)], [0, 0, 300, 80], dark=True)
    for i, az in enumerate([0, math.pi / 4, math.pi / 2]):
        add(f"marker-az{i}", "marker", YELLOW, 8, [path(curve(), 8, 24, az=az)], [0, 0, 300, 120])
    for o in (0.3, 0.6, 1.0):
        add(
            f"marker-op{int(o * 10)}",
            "marker",
            BLUE,
            8,
            [path([(30, 40), (270, 40)], 8, 24, opacity=o)],
            [0, 0, 300, 80],
        )

    # 真的用 Pencil 画时，默认粗细的 marker 笔尖记成 15.17×21.09、方向竖直，画出来约 30 高、8 厚。
    # 和我们的荧光笔对照用的都是这一种（compare.html）
    def real(points):
        return path(points, 15.17, 21.09, az=math.pi / 2)

    zigzag = [(30, 90), (80, 25), (110, 95), (135, 30), (270, 34), (180, 60), (270, 90)]
    for name, strokes, rect in (
        ("curve", [real(curve())], [0, 0, 300, 120]),
        ("turns", [real(zigzag)], [0, 0, 300, 130]),
        ("back", [real([(40, 40), (260, 42), (45, 52), (255, 56)])], [0, 0, 300, 100]),
        ("overlap", [real([(30, 50), (270, 50)]), real([(150, 15), (150, 105)])], [0, 0, 300, 120]),
        ("dot", [real([(40, 40), (40.2, 40)])], [0, 0, 80, 80]),
    ):
        add(f"real-{name}", "marker", YELLOW, 20, strokes, rect)
    lines = [real([(30, 40), (270, 40)]), real([(60, 70), (60, 160)]), real([(120, 80), (200, 160)])]
    pen = [path([(20 + 40 * i, 20), (50 + 40 * i, 150)], 6) for i in range(6)]
    for name, color in (("yellow", YELLOW), ("blue", BLUE)):
        add(f"text-{name}", "marker", color, 20, lines, [0, 0, 300, 180], under=pen[:3], over=pen[3:])
    for name, strokes, rect in (
        ("loops", [written(loops())], [0, 0, 300, 100]),
        ("letters", letters(), [0, 0, 300, 100]),
        ("small", [[(x / 3, y / 3, force) for x, y, force in one] for one in letters()], [0, 0, 100, 34]),
        ("ends", ends(), [0, 0, 240, 96]),
    ):
        add(f"hand-{name}", "pen", BLACK, 0, [], rect, hand=strokes)
    print(json.dumps(specs))


if __name__ == "__main__":
    main()
