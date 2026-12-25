"""iPad 的网页一帧只报一个点时，写出来的字和对钩是圆顺的。

用户 2026-12-25：「目前网页ipad输入体验极其糟糕，你看看那些对钩，笔迹生成能丑陋到这样是一种本事。」

iPadOS 15 的 Safari 没有 getCoalescedEvents，写得快时两个点隔几十个像素，一个对钩只有十来个点。这里把这个
接口拿掉，从一条已知的曲线上隔得很远地取点来写，再在截图上量墨迹离那条曲线多远、一路上歪不歪。
"""

from __future__ import annotations

import math

import pytest

from e2e.screen import shot
from e2e.support import IPAD_UA, draw, pick_pixel_eraser, prepare, wait_online, wait_strokes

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
    """写一个 C，点和点隔 30 多个像素：墨迹是一条圆弧，不是一段段直线，也没有折角。"""
    write(page, arc(0.35))
    wait_strokes(page, 1)
    dark = darkness(page)
    off = []
    for i in range(40, 561, 4):
        ray = (math.cos(i / 100), math.sin(i / 100))
        cut = across(dark, CX + R * ray[0], CY + R * ray[1], *ray)
        assert cut, f"{i / 100} 弧度的地方没有墨"
        off.append(cut[0])
    # 平滑会让整条弧往里收几个像素，两头收得少；中间离圆心应该一样远
    middle = off[30:-30]
    assert max(middle) - min(middle) < 1.3, middle
    assert max(abs(a - 2 * b + c) for a, b, c in zip(off, off[1:], off[2:])) < 1, off  # 折角
    assert min(off) > -0.12 * R, off


@pytest.mark.webkit
def test_a_tick_is_round_at_the_bottom(page):
    """写一个对钩：开头那一小竖还在，弯底是圆的。"""
    down = [[300, 300, 0.09], [301, 318, 0.09], [306, 340, 0.1], [318, 356, 0.12], [340, 359, 0.15]]
    up = [[382, 338, 0.22], [440, 304, 0.3], [505, 266, 0.34], [560, 233, 0.35], [585, 218, 0.3]]
    write(page, down + up)
    wait_strokes(page, 1)
    dark = darkness(page)
    first = across(dark, 301, 318, 1, 0)
    assert first and abs(first[0]) < 5, first
    # 从开头到撇的中段，每隔两个像素量一次墨的上下位置；弯底不能是尖的，一路上不能有折角
    along = [across(dark, x, 345, 0, 1, reach=26) for x in range(316, 400, 2)]
    assert all(along)
    middles = [cut[0] for cut in along]
    bends = [abs(a - 2 * b + c) for a, b, c in zip(middles, middles[2:], middles[4:])]
    assert max(bends) < 2, bends


def pick_thin(page):
    """换成细的笔：粗笔的墨宽，偏几个像素也碰得到。"""
    page.locator('#props [role="radiogroup"][aria-label="粗细"] [role="radio"]').nth(1).click()


def ink_on(dark, angle):
    """写好的 C 在这个方向上，墨的中心在窗口的哪里。"""
    ray = (math.cos(angle), math.sin(angle))
    off = across(dark, CX + R * ray[0], CY + R * ray[1], *ray)[0]
    return CX + (R + off) * ray[0], CY + (R + off) * ray[1]


@pytest.mark.webkit
def test_the_eraser_works_on_the_ink_itself(page):
    """写得快的弯，墨在采样点连成的折线里面几个像素：橡皮点在墨上，哪里都能擦掉整笔。"""
    pick_thin(page)
    for angle in (1.3, 2.4, 3.6, 4.7):
        page.click('#toolbar button[aria-label="钢笔"]')
        write(page, arc(0.35))
        wait_strokes(page, 1)
        x, y = ink_on(darkness(page), angle)
        page.click('#toolbar button[aria-label="橡皮擦"]')
        draw(page, [(x, y), (x + 0.5, y)], pointer_id=3)
        wait_strokes(page, 0)


@pytest.mark.webkit
def test_the_thinnest_pixel_eraser_bites_along_the_ink(page):
    """最细的像素橡皮沿着弯描一段：描过的地方墨没了。"""
    pick_thin(page)
    write(page, arc(0.35))
    wait_strokes(page, 1)
    dark = darkness(page)
    trail = [ink_on(dark, 2.4 + i / 40) for i in range(25)]
    before = sum(dark(x, y) for x, y in trail)
    page.click('#toolbar button[aria-label="橡皮擦"]')
    pick_pixel_eraser(page)
    draw(page, trail, pointer_id=4, pressure=0.05)
    after = darkness(page)
    assert before > 20
    assert sum(after(x, y) for x, y in trail) < 0.2 * before
