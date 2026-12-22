"""窗口变了大小却没收到 resize：两道保险各自管用，都在 Mac 的日志里留下一行
（docs/backlog/029-test-audit-1218.md 第 6 项）。

第一道是 ResizeObserver：书写区域一变就重画，不用等落笔。第二道是落笔时核对画布大小。
test_window_resize 里两道都在，审校拆掉其中任何一道，它都照样过。这里分开测：第一个用例不写字，只等画面
自己改对；第二个用例让 ResizeObserver 不起作用，只剩落笔那一道。
"""

from __future__ import annotations

import logging

from e2e.screen import close, ink_box, moved
from e2e.support import TABLET_UA, new_page, pencil_stroke, wait_online, wait_strokes
from e2e.test_window_resize import SWALLOW_RESIZE, darkest

# 让 ResizeObserver 不起作用：有这个类，但从来不报
NO_OBSERVER = "window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };"

BY_OBSERVER = "pad 窗口变了大小却没收到 resize"
BY_PEN = "pad 落笔时画布大小不对"


def open_pad(browser, port, *scripts):
    page = new_page(browser, viewport=(1180, 820), user_agent=TABLET_UA, touch=True)
    for script in (SWALLOW_RESIZE, *scripts):
        page.add_init_script(script)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def half_screen(page):
    """拖成半屏，窗口的 resize 一个都收不到。"""
    page.evaluate("() => { window.__swallowResize = true; }")
    page.set_viewport_size({"width": 590, "height": 820})
    page.wait_for_function("() => innerWidth === 590")


def canvas_fits(page):
    """画布的像素大小和它在页面上占的大小对得上：对不上时整幅画是被拉伸或压扁的。"""
    return page.evaluate(
        """() => { const c = document.querySelector('#base'); const r = c.getBoundingClientRect();
             return Math.abs(c.width - r.width * devicePixelRatio) <= 1; }"""
    )


def wait_log(page, caplog, text):
    """页面报给 Mac 的一行到了日志里。请求是页面自己发的，用页面的时钟等。"""
    for _ in range(100):
        lines = [r.getMessage() for r in caplog.records if "[诊断]" in r.getMessage()]
        if any(text in line for line in lines):
            return lines
        page.evaluate("() => new Promise((done) => setTimeout(done, 50))")
    raise AssertionError(f"日志里没有「{text}」")


def test_the_screen_is_redrawn_at_the_new_size_without_touching_it(browser, server, caplog):
    caplog.set_level(logging.WARNING)
    page = open_pad(browser, server.port)
    pencil_stroke(page, [(120 + i * 10, 420) for i in range(31)])
    wait_strokes(page, 1)
    page.wait_for_function("() => !whiteboard.input.penActive()")
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    line = ink_box(page, (60, 380, 560, 460))
    assert line and line[2] - line[0] > 280

    half_screen(page)
    # 不碰屏幕：日志里有一行，画布大小改对了，笔迹没有被压扁
    lines = wait_log(page, caplog, BY_OBSERVER)
    assert not any(BY_PEN in entry for entry in lines)
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert canvas_fits(page)
    shift = page.evaluate("() => whiteboard.viewport.toScreen(whiteboard.state.strokes[0].p[0], 0)[0]") - 120
    now = ink_box(page, (0, 380, 590, 460))
    assert abs((now[2] - now[0]) - (line[2] - line[0])) <= 2, (now, line)
    assert close(now, moved(line, round(shift), 0), 3), (now, line, shift)


def test_pen_down_repairs_the_canvas_when_nothing_reported_the_resize(browser, server, caplog):
    caplog.set_level(logging.WARNING)
    page = open_pad(browser, server.port, NO_OBSERVER)
    half_screen(page)
    assert not canvas_fits(page)  # 前提：没有别的东西先把它改好
    pencil_stroke(page, [(160 + i * 10, 420) for i in range(31)])
    wait_strokes(page, 1)
    page.wait_for_function("() => !whiteboard.input.penActive()")
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    for x in (200, 310, 420):
        assert darkest(page, x, 420) < 400, f"x={x} 处没有墨迹"
    lines = wait_log(page, caplog, BY_PEN)
    assert not any(BY_OBSERVER in entry for entry in lines)
