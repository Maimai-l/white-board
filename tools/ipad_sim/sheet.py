#!/usr/bin/env python3
"""把两个系统的截图拼成对照图：python3 tools/ipad_sim/sheet.py <结果目录>。一格一个界面，左边旧系统，右边新系统。"""

import sys
from pathlib import Path

from PIL import Image

WIDTH, GAP, ACROSS = 410, 12, 3  # 一张截图缩到多宽、间隔、一行几个界面


def sheet(folder):
    pairs = []
    for old in sorted(folder.glob("old-*.png"), key=lambda path: path.stat().st_mtime):
        shots = [Image.open(path).convert("RGB") for path in (old, folder / old.name.replace("old-", "new-", 1))]
        pairs.append([shot.resize((WIDTH, shot.height * WIDTH // shot.width)) for shot in shots])
    if not pairs:
        raise SystemExit(f"{folder} 里没有截图")
    height = max(shot.height for pair in pairs for shot in pair)
    rows = -(-len(pairs) // ACROSS)
    whole = Image.new("RGB", (ACROSS * (2 * WIDTH + 2 * GAP), rows * (height + GAP)), "#d00")
    for index, pair in enumerate(pairs):
        left, top = index % ACROSS * (2 * WIDTH + 2 * GAP), index // ACROSS * (height + GAP)
        for side, shot in enumerate(pair):
            whole.paste(shot, (left + side * (WIDTH + 2), top))
    whole.save(folder / "sheet.png")
    print(f"对照图：{folder / 'sheet.png'}")


if __name__ == "__main__":
    sheet(Path(sys.argv[1]))
