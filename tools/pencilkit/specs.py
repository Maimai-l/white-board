"""写出给 main.swift 和 compare.html 画的一组笔迹（JSON）：python3 tools/pencilkit/specs.py > specs.json

每点是 [x, y, 宽, 高, 不透明度, 力度, 方向, 倾角]，和 PKStrokePoint 的字段一一对应。
"""

import json
import math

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
    print(json.dumps(specs))


if __name__ == "__main__":
    main()
