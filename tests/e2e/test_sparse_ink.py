"""iPad 的网页一帧只报一个点时，写出来的字和对钩是圆顺的（docs/backlog/043-pen-look.md「点很稀的笔画」）。

用户 2026-12-25：「目前网页ipad输入体验极其糟糕，你看看那些对钩，笔迹生成能丑陋到这样是一种本事。」

iPadOS 15 的 Safari 没有 getCoalescedEvents，写得快时两个点隔几十个像素，一个对钩只有十来个点。这里把这个
接口拿掉，从一条已知的曲线上隔得很远地取点来写，再在截图上量墨迹离那条曲线多远、一路上歪不歪。
"""

from __future__ import annotations

import math

import pytest

from e2e.screen import shot
from e2e.support import IPAD_UA, pick_pixel_eraser, prepare, wait_online, wait_strokes

NO_MERGED = "delete PointerEvent.prototype.getCoalescedEvents;"
WRITE = """(points) => {
  const stage = document.getElementById("stage");
  let clock = performance.now();
  points.forEach(([x, y, pressure], i) => {
    const type = i === 0 ? "pointerdown" : i === points.length - 1 ? "pointerup" : "pointermove";
    const event = new PointerEvent(type, {
      clientX: x, clientY: y, pressure, tiltX: 5, tiltY: 0, pointerType: "pen", pointerId: 9,
      isPrimary: true, buttons: type === "pointerup" ? 0 : 1, bubbles: true, cancelable: true,
    });
    Object.defineProperty(event, "timeStamp", { value: (clock += 16) });
    stage.dispatchEvent(event);
  });
}"""
USUAL = 0.153  # iPad 的 Safari 里平常写字的笔压
CX, CY, R = 560, 400, 90


@pytest.fixture
def page(browser, server):
    context = browser.new_context(
        viewport={"width": 1180, "height": 800}, device_scale_factor=2, user_agent=IPAD_UA, has_touch=True
    )
    page = prepare(context.new_page())
    page.add_init_script(NO_MERGED)
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(page)
    page.click('#toolbar button[aria-label="钢笔"]')
    page.locator('#props [role="radiogroup"][aria-label="粗细"] [role="radio"]').last.click()  # 最粗的，量得准
    return page


def write(page, points):
    page.evaluate(WRITE, points)


def darkness(page):
    """每个像素有多黑，0 到 1；截图一个窗口像素是两个点。"""
    image = shot(page).convert("L")
    pixels = image.load()
    return lambda x, y: min(1.0, max(0, 200 - pixels[int(2 * x), int(2 * y)]) / 170)


def across(dark, x, y, dx, dy, reach=14):
    """过 (x, y) 沿 (dx, dy) 方向量一刀：墨的中心偏多少、有多粗。没有墨是 None。"""
    steps = [i / 4 for i in range(-4 * reach, 4 * reach + 1)]
    ink = [dark(x + dx * s, y + dy * s) for s in steps]
    total = sum(ink)
    return (sum(s * v for s, v in zip(steps, ink)) / total, total / 4) if total > 1 else None


def arc(step, start=0.4, end=5.6, force=lambda t: USUAL):
    count = round((end - start) / step)
    angles = [start + (end - start) * i / count for i in range(count + 1)]
    return [[CX + R * math.cos(a), CY + R * math.sin(a), force(i / count)] for i, a in enumerate(angles)]


@pytest.mark.webkit
def test_a_round_stroke_stays_round(page):
    """写一个 C，点和点隔 30 多个像素：墨迹沿着原来的圆走，不塌成一段段直线，也没有折角。"""
    write(page, arc(0.35))
    wait_strokes(page, 1)
    dark = darkness(page)
    off = []
    for i in range(40, 561, 4):
        cut = across(dark, CX + R * math.cos(i / 100), CY + R * math.sin(i / 100), math.cos(i / 100), math.sin(i / 100))
        assert cut, f"{i / 100} 弧度的地方没有墨"
        off.append(cut[0])
    assert max(abs(v) for v in off[8:-8]) < 0.9, off
    assert max(abs(v) for v in off) < 1.3, off
    assert max(abs(a - 2 * b + c) for a, b, c in zip(off, off[1:], off[2:])) < 1, off  # 折角


@pytest.mark.webkit
def test_a_tick_keeps_its_first_part_and_its_weight(page):
    """对钩开头那一小竖还在，弯底是圆的；轻轻落笔、越写越重，看得出来。"""
    down = [[300, 300, 0.09], [301, 318, 0.09], [306, 340, 0.1], [318, 356, 0.12], [340, 359, 0.15]]
    up = [[382, 338, 0.22], [440, 304, 0.3], [505, 266, 0.34], [560, 233, 0.35], [585, 218, 0.3]]
    write(page, down + up)
    wait_strokes(page, 1)
    dark = darkness(page)
    first = across(dark, 301, 318, 1, 0)
    assert first and abs(first[0]) < 2, first
    # 弯底最低的地方不是尖的：往左右各走 8 个像素，墨的中心抬起来不到 2.5 个
    bottom = max((across(dark, x, 355, 0, 1)[0], x) for x in range(314, 345))
    beside = [across(dark, bottom[1] + dx, 355, 0, 1)[0] for dx in (-8, 8)]
    assert max(bottom[0] - v for v in beside) < 2.5, (bottom, beside)
    # 沿着撇垂直量粗细
    slope = (0.5, 0.866)
    thin, thick = across(dark, 304, 331, 0.97, -0.25)[1], across(dark, 472.5, 285, *slope)[1]
    assert thick > 1.27 * thin, (thin, thick)


@pytest.mark.webkit
def test_rubbing_out_a_part_does_not_move_the_rest(page):
    """橡皮擦掉中间一段，剩下的还在原来的地方、一样粗。"""
    write(page, arc(0.35))
    wait_strokes(page, 1)
    before = darkness(page)
    pick_pixel_eraser(page)
    page.mouse.move(CX - R - 60, CY)
    page.mouse.down()
    page.mouse.move(CX - R + 40, CY, steps=12)
    page.mouse.up()
    page.mouse.move(1000, 700)
    page.wait_for_function("() => __t.strokes().some((s) => s.m.length > 0)")
    page.click("#props .seg button:nth-child(1)")
    page.mouse.click(CX + R * math.cos(0.8), CY + R * math.sin(0.8))  # 整笔擦：点掉下面那一截
    page.wait_for_function("() => __t.strokes().every((s) => !s.m.length && s.cut)")
    page.mouse.move(1000, 700)
    after = darkness(page)
    gone = across(after, CX + R * math.cos(1.2), CY + R * math.sin(1.2), math.cos(1.2), math.sin(1.2))
    assert gone is None
    for i in range(330, 560, 5):  # 从断口边上开始
        ray = (math.cos(i / 100), math.sin(i / 100))
        was, now = (across(dark, CX + R * ray[0], CY + R * ray[1], *ray) for dark in (before, after))
        assert now and abs(was[0] - now[0]) < 0.35 and abs(was[1] - now[1]) < 0.5, (i, was, now)
