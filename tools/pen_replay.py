#!/usr/bin/env python3
"""把真手写的笔画当成网页的 pointer 事件重新写一遍，量屏幕上的线有没有突然变粗变细（毛刺）。

    python3 tools/pen_replay.py 20261224-201031.json       # 用户发来的日志（解开 zip 之后）
    python3 tools/pen_replay.py ~/Desktop/数学.wbz --few 60 # 白板文件，只写前 60 笔

tests/e2e/test_pen_look.py 里的笔压是编的，这里拿真的再查一遍。每一笔写两次：一次是整个量程的笔压，一次按
iPad 的 Safari 那样报成十分之一左右的小读数。笔画放大三倍写，相当于平常写字，量得准一些；一屏排满不相碰的几十笔，截一次图。

量的是什么：沿写的路径取点，垂直于路径往两边数墨，得到那里的粗细。自己的另一截就在旁边、弯得太急、离两头不到两个
线宽的地方不量（量出来的不是线的粗细，或者那里本来就收尖）。报告相距 2 像素、12 像素的两处粗细最多差多少，
占这一笔中位粗细的几成。相距 2 像素差超过一成，看上去就是一个台阶。

**白板文件和日志里是用户写的东西**：只在本地跑，不提交进仓库，也不贴到公开的地方。
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "tests", ROOT, ROOT / "packages" / "inksync"):
    sys.path.insert(0, str(folder))

from playwright.sync_api import sync_playwright  # noqa: E402

from e2e.screen import shot  # noqa: E402
from e2e.support import chromium_path, start_server, wait_strokes  # noqa: E402
from e2e.test_pen_look import WRITE, open_page  # noqa: E402
from tools.ink_check import strokes_of  # noqa: E402

GROW = 3
KNEE = 0.05  # Safari 的小读数和整个量程怎么换算，见 docs/ipad-shell.zh-CN.md 7.2 节
LEFT, TOP, WIDE, HIGH = 70, 150, 1050, 560  # 写得下的地方
GAP = 24  # 两笔之间空多少
PEN = 5  # 中间那一档的钢笔，窗口像素
STEP = 0.5  # 沿路径隔多远量一次，窗口像素


def small(force):
    return force * KNEE / (1 + KNEE - force)


def readings(flat):
    """存进文件的压感是平滑过的（1.3.3 及以前每个采样走 1/4），倒回平滑以前的读数。"""
    out, before = [], None
    for value in flat[2::3]:
        raw = value if before is None else before + (value - before) * 4
        out.append(min(0.99, max(0.004, raw)))
        before = value
    return out


def along(points):
    """路径上每隔 STEP 一个点：位置、方向、走了多远。"""
    out, gone, due = [], 0.0, 0.0
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        d = math.hypot(bx - ax, by - ay)
        while d and due <= gone + d:
            t = (due - gone) / d
            out.append((ax + (bx - ax) * t, ay + (by - ay) * t, due))
            due += STEP
        gone += d
    return out


def widths(image, points, wide):
    """``[(走了多远, 那里多粗)]``，单位是窗口像素。"""
    pixels, spots = image.load(), along(points)

    def ink(x, y):
        x, y = 2 * x - 0.5, 2 * y - 0.5
        i, j = math.floor(x), math.floor(y)
        if not (0 <= i < image.width - 1 and 0 <= j < image.height - 1):
            return 0.0
        u, v = x - i, y - j
        gray = (pixels[i, j] * (1 - u) + pixels[i + 1, j] * u) * (1 - v)
        gray += (pixels[i, j + 1] * (1 - u) + pixels[i + 1, j + 1] * u) * v
        return min(1.0, max(0.0, (190 - gray) / 160))

    out, back = [], max(1, round(0.7 * wide / STEP))
    for i in range(back, len(spots) - back):
        x, y, gone = spots[i]
        if min(gone, spots[-1][2] - gone) < 2.6 * wide:
            continue
        (ax, ay, _), (bx, by, _) = spots[i - back], spots[i + back]
        dx, dy = bx - ax, by - ay
        d = math.hypot(dx, dy)
        if d < 0.97 * 2 * back * STEP:  # 弯得太急
            continue
        near = (2.1 * wide) ** 2
        if any((px - x) ** 2 + (py - y) ** 2 < near and abs(at - gone) > 2.4 * wide for px, py, at in spots[::4]):
            continue
        nx, ny = -dy / d, dx / d
        reach = int(1.2 * wide * 8)
        out.append((gone, sum(ink(x + nx * k / 8, y + ny * k / 8) for k in range(-reach, reach + 1)) / 8))
    return out


def screens(strokes):
    """一屏一屏排好：每笔是窗口里的点 ``[(x, y)]`` 和读数。太大写不下的不要。"""
    screen, x0, y0, tall = [], LEFT, TOP, 0
    for stroke in strokes:
        xs, ys = stroke["p"][0::3], stroke["p"][1::3]
        wide, high = ((max(v) - min(v)) * GROW + GAP for v in (xs, ys))
        if wide > WIDE or high > HIGH:
            continue
        if x0 + wide > LEFT + WIDE:
            x0, y0, tall = LEFT, y0 + tall, 0
        if y0 + high > TOP + HIGH:
            yield screen
            screen, x0, y0, tall = [], LEFT, TOP, 0
        points = [(x0 + (x - min(xs)) * GROW, y0 + (y - min(ys)) * GROW) for x, y in zip(xs, ys)]
        screen.append((points, readings(stroke["p"])))
        x0, tall = x0 + wide, max(tall, high)
    if screen:
        yield screen


def steepest(measured, within, middle):
    far = round(within / STEP)
    pairs = zip(measured, measured[far:])
    return max((abs(a - b) / middle for (s, a), (t, b) in pairs if abs(t - s - within) < 0.01), default=0.0)


def main():
    parser = argparse.ArgumentParser(description="把真手写的笔画从网页输入重放一遍，量粗细有没有突变。")
    parser.add_argument("file")
    parser.add_argument("--few", type=int, default=10**9, help="只写前几笔")
    parser.add_argument("--browser", default="chromium", choices=("chromium", "webkit"))
    args = parser.parse_args()
    strokes = [s for s in strokes_of(Path(args.file)) if s["tool"] == "pen" and len(s["p"]) >= 36][: args.few]
    with sync_playwright() as play, tempfile.TemporaryDirectory() as folder:
        path = {"executable_path": chromium_path()} if args.browser == "chromium" else {}
        browser = getattr(play, args.browser).launch(**path)
        server = start_server(Path(folder))
        for name, ipad in (("Safari 的小读数", True), ("整个量程", False)):
            page = open_page(browser, server, ipad)
            page.locator('#props [role="radiogroup"][aria-label="粗细"] [role="radio"]').nth(-3).click()
            near, far = [], []
            for screen in screens(strokes):
                for points, force in screen:
                    sent = [[x, y, small(f) if ipad else f, 5] for (x, y), f in zip(points, force)]
                    page.evaluate(WRITE, [[*sent, [*points[-1], 0, 5]], False])
                wait_strokes(page, len(screen), 30000)
                image = shot(page).convert("L")
                for points, _ in screen:
                    measured = widths(image, points, PEN)
                    if len(measured) > 30:
                        middle = statistics.median(value for _, value in measured)
                        near.append(steepest(measured, 2, middle))
                        far.append(steepest(measured, 12, middle))
                for _ in screen:
                    page.keyboard.press("ControlOrMeta+z")
                wait_strokes(page, 0, 30000)
            for what, found in (("相距 2 像素", near), ("相距 12 像素", far)):
                found.sort()
                at = [found[min(len(found) - 1, int(len(found) * share))] for share in (0.5, 0.9, 0.99)]
                print(f"{name}，{what}：量了 {len(found)} 笔，差最多的 {found[-1]:.0%}，", end="")
                print(f"中位 {at[0]:.0%}，九成的笔不到 {at[1]:.0%}；超过一成的 {sum(v > 0.1 for v in found)} 笔")
            page.context.close()
        server.stop()
        browser.close()


if __name__ == "__main__":
    main()
