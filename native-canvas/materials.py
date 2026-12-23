#!/usr/bin/env python3
"""生成自带的对比材料，全由固定的随机种子算出来，每次一样，没有版权问题。

    python3 native-canvas/materials.py

写进 native-canvas/materials/（不提交）：

- 写满笔迹.ink   写满约 5000 笔的白板，App 里带的
- 写满笔迹.wbz   同一块白板，在 Mac 上双击就用现在的网页画布打开
- 40 页论文.pdf  两栏正文、照片和曲线图，两边都用它比翻页

再写 App 的图标。要 Pillow。
"""

from __future__ import annotations

import math
import random
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "inksync")]

from inksync.models import new_board_meta, sanitize_stroke  # noqa: E402
from inksync.storage import FileStorage  # noqa: E402
from tests.fixtures.paper_pdf import paper_pdf  # noqa: E402
from whiteboard import profile  # noqa: E402

STROKES = 5000
TOOLS = ("pen", "marker", "highlighter")
COLORS = ("#1b1b1f", "#1b1b1f", "#1b1b1f", "#e03131", "#1971c2")
WIDTHS = (1.5, 3, 3, 3, 5)
COLUMNS, CELL_X, CELL_Y = 48, 38, 52


def curve(rng, start, end, bend, width):
    """写字的一笔：从 start 到 end 略微弯着走，压感起笔轻、中间重、收笔轻。"""
    (x0, y0), (x1, y1) = start, end
    length = math.hypot(x1 - x0, y1 - y0)
    nx, ny = (y0 - y1) * bend, (x1 - x0) * bend
    count = max(5, int(length / max(1.2, width * 0.06)))
    peak = rng.uniform(0.35, 0.75)
    points = []
    for i in range(count):
        t = i / (count - 1)
        off = 4 * t * (1 - t)
        pressure = peak * (0.35 + 0.65 * math.sin(math.pi * min(1, 0.12 + t * 0.85)))
        points += [
            round(x0 + (x1 - x0) * t + nx * off + rng.gauss(0, 0.12), 2),
            round(y0 + (y1 - y0) * t + ny * off + rng.gauss(0, 0.12), 2),
            round(pressure, 4),
        ]
    return points


def handwriting(count=STROKES, seed=32):
    """一行行像汉字的笔画，每个字 3 到 8 笔；隔几行有一道荧光笔。"""
    rng = random.Random(seed)
    strokes = []
    cell = 0
    while len(strokes) < count:
        column, row = cell % COLUMNS, cell // COLUMNS
        left, top = 60 + column * CELL_X, 60 + row * CELL_Y
        if column == 0:
            color, width = rng.choice(COLORS), rng.choice(WIDTHS)
            if row % 4 == 3:
                y = top + 16
                x1 = left + rng.uniform(300, 1200)
                strokes.append(
                    ("highlighter", "#ffd43b", 18.0, curve(rng, (left, y), (x1, y + rng.uniform(-4, 4)), 0.004, 18))
                )
        for _ in range(rng.randint(3, 8)):
            across = rng.random() < 0.45
            a = (left + rng.uniform(1, 12), top + rng.uniform(1, 32))
            b = (left + rng.uniform(18, 31), a[1] + rng.uniform(-4, 6))
            if not across:
                a = (left + rng.uniform(4, 28), top + rng.uniform(1, 12))
                b = (a[0] + rng.uniform(-14, 10), top + rng.uniform(20, 34))
            strokes.append(("pen", color, float(width), curve(rng, a, b, rng.uniform(-0.18, 0.18), width)))
        cell += 1
    return strokes[:count]


def ink_file(strokes) -> bytes:
    """App 读的格式：小端。笔数 u32；每笔：工具 u8、颜色 u32（0xRRGGBB）、笔宽 f32、点数 u16，再是每点 x y 压感 f32。"""
    out = [struct.pack("<I", len(strokes))]
    for tool, color, width, points in strokes:
        out.append(struct.pack("<BIfH", TOOLS.index(tool), int(color[1:], 16), width, len(points) // 3))
        out.append(struct.pack(f"<{len(points)}f", *points))
    return b"".join(out)


def board_file(strokes) -> bytes:
    meta = new_board_meta("canvas-comparison", {"name": "写满笔迹"})
    clean = [
        sanitize_stroke({"id": f"s{i}", "tool": tool, "color": color, "w": width, "p": points, "n": i, "dev": "sample"})
        for i, (tool, color, width, points) in enumerate(strokes)
    ]
    return FileStorage.encode(meta, clean)


def icon(size=1024) -> bytes:
    """正式外壳的图标换成绿色，主屏上分得开。"""
    import io

    from PIL import Image

    red, green, blue = Image.open(io.BytesIO(profile.icon_png(size))).convert("RGB").split()
    out = io.BytesIO()
    Image.merge("RGB", (red, blue, green)).save(out, "PNG")
    return out.getvalue()


def main() -> int:
    folder = HERE / "materials"
    folder.mkdir(exist_ok=True)
    strokes = handwriting()
    files = {
        folder / "写满笔迹.ink": ink_file(strokes),
        folder / "写满笔迹.wbz": board_file(strokes),
        folder / "40 页论文.pdf": paper_pdf(40),
        HERE / "App/Assets.xcassets/AppIcon.appiconset/icon.png": icon(),
    }
    for path, data in files.items():
        path.write_bytes(data)
        print(f"{path.relative_to(ROOT)}  {len(data) / 1e6:.1f} MB")
    print(f"{len(strokes)} 笔，{sum(len(s[3]) // 3 for s in strokes)} 个点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
