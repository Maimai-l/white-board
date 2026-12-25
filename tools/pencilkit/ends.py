"""量钢笔的两头剩多粗：python3 tools/pencilkit/ends.py specs.json [苹果的图所在的文件夹]

不给文件夹时量我们自己的（whiteboard/inkpdf.py 算的轮廓，和屏幕一样）；给了就量 main.swift 存下来的 PNG。
两边都是从图上量，用同一段代码。只看 ``hand-`` 开头的几条。每个数都是默认笔宽的几倍：

* 头：墨迹的尽头那个圆头的直径。从尽头往里走，走到「这里的宽度 = 走过的路程 × 2」的地方，那里的宽度；
* +1、+2：从尽头往里 1、2 倍笔宽处的宽度；中：这一笔中间一段的宽度，取中位数。
"""

import json
import math
import statistics
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
SCALE = 8  # main.swift 存这几条时的倍数
WIDTH = 2.68  # PencilKit 钢笔的默认笔宽


def ours(spec):
    """我们画的，和 main.swift 存的图一样大。"""
    sys.path.insert(0, str(ROOT))
    from whiteboard import inkpdf

    fine = 4
    x0, y0, wide, high = spec["rect"]
    image = Image.new("L", (wide * SCALE * fine, high * SCALE * fine))
    draw = ImageDraw.Draw(image)
    for stroke in spec["hand"]:
        # 存进文件时坐标取到 1/8，压感取到 1/255
        points = [(round(x * 8) / 8, round(y * 8) / 8, round(force * 255) / 255) for x, y, force in stroke]
        outline = inkpdf.outline_points(points, "pen", WIDTH, 0, 7)
        draw.polygon([((x - x0) * SCALE * fine, (y - y0) * SCALE * fine) for x, y in outline], fill=255)
    return image.resize((wide * SCALE, high * SCALE), Image.BOX)


def apples(spec, folder):
    return Image.open(Path(folder) / f"{spec['name']}.png").convert("RGBA").getchannel("A")


def across(image, rect, at, way):
    """过 ``at``、垂直于 ``way`` 的一刀切到的墨有多宽，单位和坐标一样；离得最近的那一截。没有墨是 0。"""
    pixels, (wide, high), step = image.load(), image.size, 1 / 16
    hits = []
    for i in range(-64, 65):
        x = int((at[0] - way[1] * i * step - rect[0]) * SCALE)
        y = int((at[1] + way[0] * i * step - rect[1]) * SCALE)
        hits.append(0 <= x < wide and 0 <= y < high and pixels[x, y] > 127)
    near = min((abs(i - 64), i) for i, hit in enumerate(hits) if hit)[1] if any(hits) else None
    if near is None or abs(near - 64) > 24:
        return 0.0
    low = high = near
    while low and hits[low - 1]:
        low -= 1
    while high + 1 < len(hits) and hits[high + 1]:
        high += 1
    return (high - low + 1) * step


def unit(a, b):
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def end(image, rect, points):
    """``points`` 的开头这一头：(圆头的直径, 往里 1 倍、2 倍笔宽处的宽度)。"""
    inner = next(p for p in points if math.dist(p[:2], points[0][:2]) > 3)
    way = unit(points[0][:2], inner[:2])
    along = [i / 16 for i in range(-64, 224)]
    wide = [across(image, rect, (points[0][0] + way[0] * s, points[0][1] + way[1] * s), way) for s in along]
    first = next(i for i, w in enumerate(wide) if w > 0.5)  # 笔迹在这里弯的话，斜着擦过的边不算
    depth = [(along[i] - along[first], wide[i]) for i in range(first, len(along))]
    cap = next(w for d, w in depth if d and w <= 2 * d)
    return [cap] + [next(w for d, w in depth if d >= n * WIDTH) for n in (1, 2)]


def main():
    specs = [s for s in json.loads(Path(sys.argv[1]).read_text()) if s.get("hand")]
    print("笔迹 | 起笔 头 +1 +2 | 中 | 收笔 头 +1 +2")
    for spec in specs:
        image = apples(spec, sys.argv[2]) if len(sys.argv) > 2 else ours(spec)
        rect = spec["rect"]
        for n, stroke in enumerate(spec["hand"]):
            if math.dist(stroke[0][:2], stroke[-1][:2]) < 4 * WIDTH:
                continue  # 点、首尾碰在一起的圆：两头量不出来
            count = len(stroke)
            middle = [
                across(image, rect, stroke[i][:2], unit(stroke[i - 1][:2], stroke[i + 1][:2]))
                for i in range(count * 3 // 10, count * 7 // 10)
            ]
            rows = end(image, rect, stroke), [statistics.median(middle)], end(image, rect, stroke[::-1])
            print(spec["name"], n, *("| " + " ".join(f"{v / WIDTH:.2f}" for v in row) for row in rows))


if __name__ == "__main__":
    main()
