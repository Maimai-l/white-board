#!/usr/bin/env python3
"""拿真手写出来的笔迹检查钢笔和马克笔的轮廓：有没有缺墨、边缘圆不圆、屏幕和导出是不是同一个形状。

    python3 tools/ink_check.py ~/Desktop/数学.wbz          # 白板文件
    python3 tools/ink_check.py 20261224-201031.json        # 用户发来的日志（解开 zip 之后）

改了笔迹的算法（stroke.js、inkpdf.py）之后，除了标准样例，再拿自己的几块白板跑一遍：样例只有三十几条，
真手写的抖动、急停、折返样例里没有。同一批笔迹按细、中、粗三种笔宽各查一次。

量的是什么：沿路径取点，以每个点为圆心、笔的半径为半径画圆，圆里每个方向都应当有墨。
「缺墨」是半径一半以内没有墨（笔画里有洞或断口）；「边缘差」是最外面一圈离轮廓还差多少，按半径算。
有缺墨、或者两边对不上时退出码是 1。

**白板文件和日志里是用户写的东西**：只在本地跑，不提交进仓库，也不贴到公开的地方。
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "packages" / "inksync"))

from inksync.codec import decode_points_b64  # noqa: E402
from whiteboard import inkpdf  # noqa: E402

WIDTHS = (1.5, 4, 13)
SPOTS = 30  # 一笔最多查这么多个位置
HOLE = 0.02  # 离轮廓不到这么远的不算缺墨：只是取点的误差

SCREEN = """
const { strokeOutline } = await import(process.argv[1]);
let text = "";
for await (const chunk of process.stdin) text += chunk;
process.stdout.write(JSON.stringify(JSON.parse(text).map((s) => strokeOutline(s))));
"""


def strokes_of(path: Path) -> list[dict]:
    """白板文件或日志里的笔画，点列是扁平数组 ``[x, y, 压感, ...]``。"""
    if path.suffix == ".wbz":
        saved = json.loads(zlib.decompress(path.read_bytes()))["strokes"]
        found = [{**s, "p": decode_points_b64(s["p"])} for s in saved if isinstance(s.get("p"), str)]
    else:
        log = json.loads(path.read_text("utf-8"))
        found = [*(log.get("before") or []), *(log.get("strokes") or [])]
    return [s for s in found if s.get("tool") in ("pen", "marker") and s.get("p")]


def screen_outlines(strokes: list[dict]) -> list[list]:
    script = (ROOT / "packages/inksync/inksync/web/stroke.js").as_uri()
    command = ["node", "--input-type=module", "-e", SCREEN, script]
    return json.loads(
        subprocess.run(command, input=json.dumps(strokes), capture_output=True, text=True, check=True).stdout
    )


def winding(poly, x, y) -> int:
    turns = 0
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay <= y) != (by <= y):
            side = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
            turns += (side > 0) if by > ay else -(side < 0)
    return turns


def distance(poly, x, y) -> float:
    best = math.inf
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = bx - ax, by - ay
        span = dx * dx + dy * dy
        t = 0 if span == 0 else max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / span))
        best = min(best, math.hypot(ax + t * dx - x, ay + t * dy - y))
    return best


def measure(stroke: dict, outline: list) -> tuple[float, float]:
    """``(缺墨有多深, 边缘差占半径多少)``。"""
    poly = inkpdf.flatten(inkpdf.quad_commands(outline), 4)
    radius = max(stroke["w"], 0.6) / 2
    points = inkpdf.points_of(stroke)
    radii = inkpdf.held_radii(stroke["tool"], stroke["w"], points)
    path = inkpdf._path_of([(x, y, r) for (x, y, _), r in zip(points, radii)])
    hole = edge = 0.0
    for x, y, r in path[:: max(1, len(path) // SPOTS)]:
        for k in range(16):
            for part in (0, 0.5, 0.97):
                # 挪开一点点：正好落在轮廓顶点的高度上时，绕数会算错
                px = x + part * r * math.cos(k * math.pi / 8) + 1e-7
                py = y + part * r * math.sin(k * math.pi / 8) + 2e-7
                if winding(poly, px, py):
                    continue
                away = distance(poly, px, py)
                edge = max(edge, away / radius)
                if part < 0.9:
                    hole = max(hole, away)
    return hole, edge


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    strokes = [s for name in argv[1:] for s in strokes_of(Path(name).expanduser())]
    if not strokes:
        print("没有钢笔或马克笔的笔迹")
        return 2
    print(f"{len(strokes)} 笔")
    bad = False
    for width in WIDTHS:
        sized = [{**{k: s[k] for k in ("tool", "p")}, "color": "#000000", "w": width, "cut": 0} for s in strokes]
        screen = screen_outlines(sized)
        apart = 0.0
        holes = rough = 0
        worst = 0.0
        with ProcessPoolExecutor() as pool:
            measured = list(pool.map(measure, sized, screen, chunksize=8))
        for stroke, outline, (hole, edge) in zip(sized, screen, measured):
            export = inkpdf.outline_points(inkpdf.points_of(stroke), stroke["tool"], width, 0)
            if len(export) != len(outline):
                apart = math.inf
            else:
                apart = max([apart] + [math.dist(a, b) for a, b in zip(export, outline)])
            holes += hole > HOLE
            rough += edge > 0.1
            worst = max(worst, edge)
        bad = bad or bool(holes) or apart > 1e-9
        print(
            f"笔宽 {width}：缺墨 {holes} 笔；边缘差超过半径一成 {rough} 笔，最多 {worst:.2f}；"
            f"屏幕和导出最多差 {apart:.1e}"
        )
    return int(bad)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
