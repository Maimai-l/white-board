"""只重画屏幕上一小块时，重叠的笔迹谁在上面不能变：擦除、拖动画布都只重画变了的那一块。"""

from __future__ import annotations

import pytest

from e2e.screen import count, shot
from e2e.support import draw, open_mac, wait_strokes

pytestmark = pytest.mark.webkit

# 红线从左到右横穿过去，蓝线竖在右边，先写；两条线交叉的地方
CROSSING = (747, 398, 753, 402)


def blue(r, g, b):
    return b > 200 and r < 90


def red(r, g, b):
    return r > 200 and b < 110


def line(start, end, steps=12):
    (x0, y0), (x1, y1) = start, end
    return [(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps) for i in range(steps + 1)]


def color(page, name):
    page.click(f'#props .swatch[aria-label="{name}"]')


def crossed_lines(page):
    """先写一条蓝的竖线，再写一条红的横线压在它上面。"""
    page.click('#toolbar [aria-label^="马克笔"]')
    color(page, "蓝色")
    draw(page, line((750, 340), (750, 460)), "mouse")
    color(page, "红色")
    draw(page, line((240, 400), (900, 400)), "mouse")
    wait_strokes(page, 2)


def test_erasing_leaves_the_later_line_on_top(browser, server):
    """在交叉的地方再写一笔、整笔擦掉，红线还压在蓝线上面。"""
    mac = open_mac(browser, server.port)
    crossed_lines(mac)
    before = shot(mac, CROSSING)
    assert count(before, red) == 24 and count(before, blue) == 0, "红线后写，应该在上面"

    draw(mac, line((240, 330), (780, 470)), "mouse")
    wait_strokes(mac, 3)
    mac.click('#toolbar [aria-label^="橡皮"]')
    draw(mac, line((250, 310), (250, 350)), "mouse")
    wait_strokes(mac, 2)

    after = shot(mac, CROSSING)
    assert count(after, blue) == 0, "蓝线跑到红线上面了"
    assert after.tobytes() == before.tobytes()


def test_scrolling_back_leaves_the_later_line_on_top(browser, server):
    """滚到看不见再滚回来，露出来的那一块是补画的，红线还压在蓝线上面。"""
    mac = open_mac(browser, server.port)
    crossed_lines(mac)
    before = shot(mac, CROSSING)
    mac.mouse.move(600, 600)
    for step in (300, 300, -300, -300):
        mac.mouse.wheel(0, step)
        shot(mac)

    after = shot(mac, CROSSING)
    assert count(after, blue) == 0, "蓝线跑到红线上面了"
    assert after.tobytes() == before.tobytes()
