"""窗口变了大小，笔迹还落在笔尖底下（用户 2026-12-09 反馈：支持台前调度的 iPad 上，尤其是 Safari 分屏、
半屏的时候，笔迹和落笔的位置差得很远）。

在 Chromium 里窗口一变就会发 resize，测不出来。iPad 上的 Safari 在台前调度和分屏里拖窗口时，resize 不一定
到、到了也可能早于排版定下来，于是页面以为窗口还是原来的大小。这里在页面加载前装一个拦截，把窗口和
visualViewport 的 resize（以及 orientationchange）都吞掉，模拟「窗口变了却没收到消息」；之后把窗口改成
半屏，用 Pencil 写一笔，截图看墨迹是不是在笔走过的地方。
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image

from e2e.support import TABLET_UA, new_page, pencil_stroke, wait_online, wait_strokes

SWALLOW_RESIZE = """
(() => {
  const swallow = (event) => { if (window.__swallowResize) event.stopImmediatePropagation(); };
  for (const name of ["resize", "orientationchange"]) window.addEventListener(name, swallow, true);
  if (window.visualViewport) window.visualViewport.addEventListener("resize", swallow);
})();
"""


def darkest(page, x, y):
    """截图上 (x, y) 附近 ±4 像素里最暗的一点（R+G+B），白纸是 765 上下。"""
    shot = page.screenshot(clip={"x": x - 4, "y": y - 4, "width": 9, "height": 9})
    image = Image.open(BytesIO(shot)).convert("RGB")
    data = image.tobytes()
    return min(data[i] + data[i + 1] + data[i + 2] for i in range(0, len(data), 3))


def test_ink_lands_under_the_pencil_after_the_window_shrinks_to_half_without_a_resize_event(browser, server):
    page = new_page(browser, viewport=(1180, 820), user_agent=TABLET_UA, touch=True)
    page.add_init_script(SWALLOW_RESIZE)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)

    page.evaluate("() => { window.__swallowResize = true; }")
    page.set_viewport_size({"width": 590, "height": 820})  # 拖成半屏
    page.wait_for_function("() => innerWidth === 590")

    top = page.evaluate("() => whiteboard.input.stage.getBoundingClientRect().top")
    y = top + 420
    pencil_stroke(page, [(160 + i * 10, y) for i in range(31)])  # 从 x=160 横着写到 x=460
    wait_strokes(page, 1)
    page.wait_for_function("() => !whiteboard.input.penActive()")
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")

    # 笔走过的地方有墨
    for x in (200, 310, 420):
        assert darkest(page, x, y) < 400, f"x={x} 处没有墨迹"
    # 笔画记下来的位置也在笔尖底下
    start = page.evaluate(
        "() => { const s = whiteboard.state.strokes[0]; return whiteboard.viewport.toScreen(s.p[0], s.p[1]); }"
    )
    assert abs(start[0] - 160) < 6 and abs(start[1] + top - y) < 6
