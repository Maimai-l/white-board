"""分页的对照样例：Mac（whiteboard/pagination.py）和网页（own-pages.js）算出来要一样。

``python tests/page_samples.py`` 重新写 tests/fixtures/pages.json。有意改了分页规则时才跑。
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from whiteboard import pagination

FILE = Path(__file__).parent / "fixtures" / "pages.json"
CANVASES = [
    {"mode": "infinite"},
    {"mode": "column", "width": 1000},
    {"mode": "column"},
    {"mode": "fixed", "width": 600, "height": 900},
]


def strokes(seed: int):
    """几段字、空白、一两条长竖线和远处的一笔，尺寸都从 ``seed`` 来。"""
    dice = random.Random(seed)
    out = []
    y = dice.uniform(-300, 300)
    for _ in range(dice.choice([0, 1, 3, 25, 60])):
        x = dice.uniform(-200, 900)
        points = [
            round(value, 2) for _ in range(3) for value in (x + dice.uniform(0, 90), y + dice.uniform(0, 24), 0.5)
        ]
        out.append(
            {
                "tool": dice.choice(["pen", "pen", "highlighter", "text", "sparkle"]),
                "p": points,
                "w": dice.choice([2, 4.5, 20]),
            }
        )
        if out[-1]["tool"] == "sparkle":
            out[-1]["glow"] = 3  # 没有自己字段的，服务端收下时已经改成笔迹
        y += dice.choice([0, 3, 40, 40, 90, 700])
    if out and dice.random() < 0.5:
        top = out[0]["p"][1]
        out.append({"tool": "pen", "p": [-250, top - 10, 0.5, -250, round(y + dice.uniform(-400, 40), 2), 0.5], "w": 3})
    if out and dice.random() < 0.2:
        out.append({"tool": "pen", "p": [5000, round(y + 3000, 2), 0.5, 5400, round(y + 3010, 2), 0.5]})
    return out


def samples():
    for seed in range(24):
        meta = {"canvas": CANVASES[seed % len(CANVASES)]}
        ink = strokes(seed)
        for paper in ("a4", "content") if seed % 3 else ("letter", "a3"):
            size = paper if paper == "content" else pagination.paper_size(paper)
            pages = pagination.auto_pages(meta, ink, size)
            yield {
                "meta": meta,
                "strokes": ink,
                "paper": paper,
                "pages": pages,
                "whole": pagination.whole_page(meta, ink),
            }


if __name__ == "__main__":
    FILE.write_text(json.dumps(list(samples()), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
