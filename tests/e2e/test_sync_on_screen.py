"""另一台设备的屏幕上真的画出来了（docs/backlog/029-test-audit-1218.md 第 1 项）。

套索、文字的同步原来只比两台设备的数据。审校把「收到更新就重画」「加粗」「颜色」各自改坏，
测试照样过：数据到了，用户在另一台上看到的还是老样子。这里在接收那台的截图上取像素：
老位置空了、新位置有墨迹，粗体的墨迹更多，红字是红的，深色页上的白字看得见。
"""

from __future__ import annotations

import io

from PIL import Image

from e2e.screen import carry, close, count, ink, ink_box, is_red, is_white, moved, shot
from e2e.support import finger_drag, finger_hold, finger_tap, open_pages, touch_frames, wait_strokes
from e2e.test_lasso import BUBBLE, after_pencil, handle_centers, ipad_with_selection, mac_with_selection, mouse_drag
from e2e.test_text import BAR, box_on_screen, drag, drop, page_middle, type_at, typed_box

# test_lasso 的 INK 那一笔（400–560，300–330）在 iPad 窗口上落在这一块里
AROUND = (380, 280, 580, 350)
FIRST = "() => JSON.stringify(whiteboard.state.strokes.map((s) => s.p))"


def wait_changed(page, before):
    """等这台设备的白板数据和 ``before``（:data:`FIRST` 的返回值）不一样。"""
    page.wait_for_function(f"(before) => ({FIRST})() !== before", arg=before)


def test_ink_moved_with_the_lasso_leaves_its_old_place_on_the_other_screen(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    here = carry(ipad, mac, AROUND)
    there = moved(here, 0, 200)
    before = ink_box(mac, here)
    assert before and ink(mac, there) == 0
    data = mac.evaluate(FIRST)
    ipad.bring_to_front()
    after_pencil(ipad)
    finger_drag(ipad, (480, 315), (480, 515))
    wait_changed(mac, data)
    assert ink(mac, here) == 0, "笔迹挪走了，Mac 的屏幕上老位置还画着"
    assert close(ink_box(mac, there), moved(before, 0, 200)), "Mac 的屏幕上新位置没有画出来"
    # iPad 自己的屏幕也一样
    assert ink(ipad, AROUND) == 0 and ink(ipad, moved(AROUND, 0, 200)) > 0

    data = mac.evaluate(FIRST)
    ipad.keyboard.press("Meta+z")
    wait_changed(mac, data)
    assert close(ink_box(mac, here), before) and ink(mac, there) == 0, "撤销之后没有画回老位置"


def test_ink_scaled_on_the_mac_is_drawn_larger_on_the_other_screen(browser, server):
    mac, other = mac_with_selection(browser, server)
    region = (300, 200, 900, 640)
    there = carry(mac, other, region)
    small = ink_box(other, there)
    amount = ink(other, there)
    data = other.evaluate(FIRST)
    mac.bring_to_front()
    *_, (hx, hy) = handle_centers(mac)
    mouse_drag(mac, (hx, hy), (hx + 160, hy + 60))
    wait_changed(other, data)
    large = ink_box(other, there)
    assert large[2] - large[0] > (small[2] - small[0]) * 1.5
    assert ink(other, there) > amount * 1.8  # 线也变粗了，不只是变长


def test_ink_cut_and_restored_disappears_and_comes_back_on_the_other_screen(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    here = carry(ipad, mac, AROUND)
    before = ink_box(mac, here)
    ipad.bring_to_front()
    finger_tap(ipad, f'{BUBBLE} button:has-text("剪切")', hold_ms=80)
    wait_strokes(mac, 0)
    assert ink(mac, here) == 0
    ipad.keyboard.press("Meta+z")
    wait_strokes(mac, 1)
    assert close(ink_box(mac, here), before)


def test_a_moved_text_box_leaves_its_old_place_on_the_other_screen(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    here = carry(mac, other, (290, 190, 610, 300))
    there = moved(here, 0, 220)
    before = ink_box(other, here)
    assert before and ink(other, there) == 0
    data = other.evaluate(FIRST)
    mac.bring_to_front()
    drag(mac, (450, 240), (450, 460))
    wait_changed(other, data)
    assert ink(other, here) == 0, "字挪走了，另一台的屏幕上老位置还画着"
    assert close(ink_box(other, there), moved(before, 0, 220))


def enlarge(page):
    """选中的字放大几档，笔画里面有实心的颜色：小字的笔画在有的机器上只剩抗锯齿的边。"""
    for _ in range(4):
        page.keyboard.press("Meta+Equal")


BIG = "() => (whiteboard.state.strokes[0] || {}).fs * whiteboard.viewport.scale > 30"


def test_bold_text_is_drawn_heavier_on_both_screens(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other, "牛顿第二定律 Force")
    here = (290, 190, 610, 300)
    there = carry(mac, other, here)
    screens = ((mac, here), (other, there))
    # 数深色像素：同样的字，粗体的墨迹要多出一截
    thin = [ink(page, box) for page, box in screens]
    assert min(thin) > 0
    mac.bring_to_front()
    mac.keyboard.press("Meta+b")
    other.wait_for_function("() => (whiteboard.state.strokes[0].b || []).length === 2")
    bold = [ink(page, box) for page, box in screens]
    assert all(b > t * 1.2 for b, t in zip(bold, thin)), (thin, bold)


def test_text_turned_red_is_red_on_the_other_screen(browser, server):
    """在触摸设备上选中文字改成红色，Mac 的屏幕上是红字，没有黑字留下。"""
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    enlarge(mac)
    other.wait_for_function(BIG)
    mac.mouse.click(900, 650)  # 取消选中
    here = (290, 190, 610, 340)
    black = ink(mac, here)
    assert black > 0 and ink(mac, here, is_red) == 0
    other.bring_to_front()
    x0, y0, x1, y1 = box_on_screen(other)
    finger_hold(other, (x0 + x1) / 2, (y0 + y1) / 2, 80)
    other.wait_for_selector(BAR, state="visible")
    other.tap(f"{BAR} .tf-color")
    other.tap('#ui .text-format-menu [aria-label="红色"]')
    mac.wait_for_function("() => whiteboard.state.strokes[0].color === '#ff3b30'")
    assert ink(mac, here, is_red) > black * 0.4  # 原来黑的地方大多变红了
    assert ink(mac, here) == 0


def test_white_text_on_a_dark_page_can_be_read_on_the_other_screen(browser, server):
    mac, other = open_pages(browser, server.port)
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 800), (24, 32, 48)).save(buffer, "PNG")
    drop(mac, "幻灯片.png", "image/png", buffer.getvalue())
    x, y = page_middle(mac)
    around = (x - 60, y - 60, x + 260, y + 60)
    dark = lambda r, g, b: r < 40 and g < 50 and b < 70  # noqa: E731
    for page in (mac, other):  # 页面的图取回来、画出来了
        page.bring_to_front()
        page.wait_for_function(
            "() => whiteboard.renderer.images.get(0) && !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty"
        )
    screens = ((mac, around), (other, carry(mac, other, around)))
    for page, box in screens:  # 打字之前：整块都是深色的页，一点白都没有
        image = shot(page, box)
        assert count(image, dark) > image.width * image.height * 0.95 and count(image, is_white) == 0
    mac.bring_to_front()
    mac.keyboard.press("t")
    type_at(mac, x, y, "牛顿第二定律")
    enlarge(mac)
    mac.keyboard.press("Escape")
    other.wait_for_function(BIG)
    for page, box in screens:
        image = shot(page, box)
        drawn = image.width * image.height - count(image, dark)  # 和打字之前不一样的地方
        assert count(image, is_white) > drawn * 0.3 > 0, "深色页上看不见字"


def test_a_pinch_inside_the_selection_is_drawn_on_the_other_screen(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    region = carry(ipad, mac, (300, 200, 800, 460))
    small = ink_box(mac, region)
    data = mac.evaluate(FIRST)
    ipad.bring_to_front()
    after_pencil(ipad)
    touch_frames(ipad, [((470 - 20 * i, 315), (490 + 20 * i, 315)) for i in range(6)])
    wait_changed(mac, data)
    large = ink_box(mac, region)
    assert large[2] - large[0] > (small[2] - small[0]) * 1.5
