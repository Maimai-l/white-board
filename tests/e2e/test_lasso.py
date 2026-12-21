"""套索（docs/backlog/017-lasso.md）：圈住写好的笔迹，拖动、拉角放大缩小、剪切 / 拷贝 / 删除 / 复制、粘贴。

前半是黑盒测试：像用户一样在工具栏或笔具盘里选套索，用鼠标、Pencil、手指圈、拖、点菜单，
看屏幕上的虚线轮廓、四角圆点、菜单，以及另一台设备上的笔迹（同步出去的结果）。
最后两个是接口层的测试：直接调用白板的 updateStrokes / insertStrokes / deleteStrokes，
测同步和一步撤销。
"""

from __future__ import annotations

import math

from e2e.support import (
    MENU,
    draw,
    enable_pk_picker,
    finger_drag,
    finger_tap,
    open_mac,
    open_pages,
    open_touch,
    pencil_stroke,
    touch_frames,
    view,
    wait_strokes,
)

LASSO_MAC = '#toolbar button[aria-label="选择"]'
LASSO_PK = '#pk-host button[title="套索"]'
PEN_PK = '#pk-host [data-tool="pen"]'
OUTLINE = "#ui .lasso-outline"
HANDLES = "#ui .lasso-handle"
BUBBLE = "#ui .lasso-menu"

FIRST_X = "() => whiteboard.state.strokes.length ? whiteboard.state.strokes[0].p[0] : null"
WIDTHS = "() => whiteboard.state.strokes.map((s) => s.w)"
SCALE = "() => whiteboard.viewport.scale"
INK = [(400, 300), (440, 330), (480, 300), (520, 330), (560, 300)]


def ring(cx, cy, r, n=28):
    """绕 (cx, cy) 一圈的点，首尾相接：套索圈。"""
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def mouse_path(page, points):
    page.mouse.move(*points[0])
    page.mouse.down()
    for x, y in points[1:]:
        page.mouse.move(x, y)
    page.mouse.up()


def mouse_drag(page, start, end, steps=10):
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=steps)
    page.mouse.up()


def first_x(page):
    return page.evaluate(FIRST_X)


def wait_first_x(page, want, tolerance=1.0):
    page.wait_for_function(
        f"([want, tol]) => {{ const x = ({FIRST_X})(); return x !== null && Math.abs(x - want) < tol; }}",
        arg=[want, tolerance],
    )


def handle_centers(page):
    """四个角上的圆点在屏幕上的中心，按左上、右上、左下、右下排。"""
    boxes = [page.locator(HANDLES).nth(i).bounding_box() for i in range(4)]
    centers = [(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2) for b in boxes]
    return sorted(centers, key=lambda c: (round(c[1]), c[0]))


def mac_with_selection(browser, server):
    """Mac 上写一笔、选套索、圈住它；另开一台触摸设备看同步。"""
    mac, other = open_pages(browser, server.port)
    mouse_path(mac, INK)
    wait_strokes(other, 1)
    mac.click(LASSO_MAC)
    mouse_path(mac, ring(480, 315, 130))
    mac.wait_for_selector(OUTLINE, state="visible")
    return mac, other


# ------------------------------------------------------------------- Mac


def test_mac_lasso_shows_a_dashed_outline_and_four_corner_dots(browser, server):
    mac, _ = mac_with_selection(browser, server)
    assert mac.locator(OUTLINE).evaluate("(n) => getComputedStyle(n).strokeDasharray") not in ("", "none")
    assert mac.locator(HANDLES).count() == 4
    # 圆点在笔迹四周，不压在笔迹上
    (x0, y0), _, _, (x1, y1) = handle_centers(mac)
    assert x0 < 400 and y0 < 300 and x1 > 560 and y1 > 330


def test_mac_dragging_the_selection_moves_the_ink_on_every_device_and_undo_puts_it_back(browser, server):
    mac, other = mac_with_selection(browser, server)
    start = first_x(other)
    scale = mac.evaluate(SCALE)
    mouse_drag(mac, (480, 315), (580, 415))
    wait_first_x(other, start + 100 / scale)
    assert other.evaluate("() => whiteboard.state.strokes.length") == 1
    # 轮廓跟着笔迹走
    (x0, _), *_ = handle_centers(mac)
    assert x0 > 450
    mac.keyboard.press("Control+z")
    wait_first_x(other, start)


def test_mac_dragging_a_corner_dot_scales_the_ink_and_its_width(browser, server):
    mac, other = mac_with_selection(browser, server)
    width = other.evaluate(WIDTHS)[0]
    *_, (hx, hy) = handle_centers(mac)
    mouse_drag(mac, (hx, hy), (hx + 160, hy + 60))
    other.wait_for_function(f"(w) => ({WIDTHS})()[0] > w * 1.3", arg=width)
    span = other.evaluate("() => { const p = whiteboard.state.strokes[0].p; return p[p.length - 3] - p[0]; }")
    assert span > 160 * 1.3


def test_mac_right_click_offers_cut_copy_duplicate_delete_with_shortcuts(browser, server):
    mac, other = mac_with_selection(browser, server)
    mac.mouse.click(480, 315, button="right")
    mac.wait_for_selector(MENU)
    labels = mac.locator(f"{MENU} .menu-label").all_inner_texts()
    shortcuts = mac.locator(f"{MENU} .menu-shortcut").all_inner_texts()
    assert labels == ["剪切", "拷贝", "复制", "删除"]
    assert shortcuts == ["⌘X", "⌘C", "⌘D", "⌫"]
    mac.locator(f"{MENU} .menu-item", has_text="复制").click()
    wait_strokes(other, 2)
    # 复制出来的那一份是选中的：退格删掉它，原来那一笔还在
    mac.keyboard.press("Backspace")
    wait_strokes(other, 1)


def test_mac_shortcuts_cut_and_paste(browser, server):
    mac, other = mac_with_selection(browser, server)
    mac.keyboard.press("Control+x")
    wait_strokes(other, 0)
    assert mac.locator(OUTLINE).count() == 0
    mac.mouse.move(700, 500)
    mac.keyboard.press("Control+v")
    wait_strokes(other, 1)
    mac.keyboard.press("Control+d")
    wait_strokes(other, 2)


def test_a_loop_around_empty_paper_selects_nothing(browser, server):
    mac = open_mac(browser, server.port)
    mouse_path(mac, INK)
    mac.click(LASSO_MAC)
    mouse_path(mac, ring(800, 600, 80))
    # 指针事件是同步处理的：松开鼠标时界面已经是最终的样子
    assert mac.locator(OUTLINE).count() == 0
    assert mac.locator(HANDLES).count() == 0
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 1


def test_choosing_another_tool_drops_the_selection(browser, server):
    mac, _ = mac_with_selection(browser, server)
    mac.click('#toolbar button[aria-label="钢笔"]')
    mac.wait_for_selector(OUTLINE, state="detached")


# ------------------------------------------------------------------- iPad


def ipad_with_selection(browser, server):
    """iPad 上用 Pencil 写一笔、在笔具盘里选套索、用 Pencil 圈住它。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    pencil_stroke(ipad, INK)
    wait_strokes(mac, 1)
    ipad.click(LASSO_PK)
    pencil_stroke(ipad, ring(480, 315, 130))
    ipad.wait_for_selector(OUTLINE, state="visible")
    return mac, ipad


def after_pencil(ipad):
    """Pencil 刚抬起的那一会儿手指算手掌（input.js 的 PALM_GRACE），等它过去再用手指，和真手一样。"""
    ipad.wait_for_function("() => !whiteboard.input.penActive()")


def test_the_ipad_picker_has_the_lasso_between_eraser_and_ruler(browser, server):
    ipad = open_touch(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    order = ipad.evaluate(
        """() => ['橡皮擦', '套索', '尺子'].map((t) => {
             const r = document.querySelector(`#pk-host button[title="${t}"]`).getBoundingClientRect();
             return r.left + r.width / 2;
           })"""
    )
    assert order == sorted(order)


def test_ipad_pencil_lasso_shows_apples_menu_and_duplicates(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    ipad.wait_for_selector(BUBBLE, state="visible")
    assert ipad.locator(f"{BUBBLE} button").all_inner_texts() == ["剪切", "拷贝", "删除", "复制"]
    finger_tap(ipad, f'{BUBBLE} button:has-text("复制")', hold_ms=80)
    wait_strokes(mac, 2)


def test_ipad_finger_drags_the_selection_but_pans_the_board_elsewhere(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    start = first_x(mac)
    scale = ipad.evaluate(SCALE)
    before = view(ipad)
    after_pencil(ipad)
    finger_drag(ipad, (480, 315), (480 + 120, 315), steps=12)
    wait_first_x(mac, start + 120 / scale)
    assert view(ipad) == before
    # 圈外的手指照常拖动白板，笔迹不动
    finger_drag(ipad, (900, 650), (900, 550), steps=12)
    ipad.wait_for_function("(y) => __t.view()[1] < y - 50", arg=before[1])
    assert abs(first_x(mac) - (start + 120 / scale)) < 1


def test_ipad_pinching_inside_the_selection_scales_it_not_the_board(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    width = mac.evaluate(WIDTHS)[0]
    scale = ipad.evaluate(SCALE)
    frames = [((470 - 20 * i, 315), (490 + 20 * i, 315)) for i in range(8)]
    after_pencil(ipad)
    touch_frames(ipad, frames)
    mac.wait_for_function(f"(w) => ({WIDTHS})()[0] > w * 1.5", arg=width)
    assert ipad.evaluate(SCALE) == scale


def test_ipad_tap_on_empty_paper_after_copy_offers_paste(browser, server):
    mac, ipad = ipad_with_selection(browser, server)
    finger_tap(ipad, f'{BUBBLE} button:has-text("拷贝")', hold_ms=80)
    pencil_stroke(ipad, [(800, 600)])
    ipad.wait_for_selector(f'{BUBBLE} button:has-text("粘贴")')
    finger_tap(ipad, f'{BUBBLE} button:has-text("粘贴")', hold_ms=80)
    wait_strokes(mac, 2)
    # 贴在点的地方：新的那一份的中心在 (800, 600) 附近
    center = ipad.evaluate(
        """() => {
          const s = whiteboard.state.strokes[whiteboard.state.strokes.length - 1];
          const xs = s.p.filter((_, i) => i % 3 === 0), ys = s.p.filter((_, i) => i % 3 === 1);
          const mid = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
          return whiteboard.viewport.toScreen(mid[0], mid[1]);
        }"""
    )
    rect = ipad.evaluate(
        "() => { const r = document.getElementById('stage').getBoundingClientRect(); return [r.left, r.top]; }"
    )
    assert abs(center[0] + rect[0] - 800) < 8 and abs(center[1] + rect[1] - 600) < 8


# ------------------------------------------------------------------- 接口层


def moved(page, dx):
    return page.evaluate(
        """(dx) => whiteboard.state.strokes.map((s) => ({ ...s, p: s.p.map((v, i) => (i % 3 === 0 ? v + dx : v)) }))""",
        dx,
    )


def test_moving_strokes_syncs_and_undoes_in_one_step(browser, server):
    mac, ipad = open_pages(browser, server.port)
    draw(mac, [(300, 300), (360, 330), (420, 300)], pointer_type="mouse")
    wait_strokes(ipad, 1)
    start = ipad.evaluate(FIRST_X)
    mac.evaluate("(strokes) => whiteboard.updateStrokes(strokes)", moved(mac, 100))
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start + 100)
    mac.evaluate("() => whiteboard.undo()")
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start)
    mac.evaluate("() => whiteboard.redo()")
    ipad.wait_for_function(f"(want) => Math.abs(({FIRST_X})() - want) < 0.01", arg=start + 100)
    assert ipad.evaluate("() => whiteboard.state.strokes.length") == 1


def test_copied_strokes_and_deleted_strokes_sync(browser, server):
    mac, ipad = open_pages(browser, server.port)
    draw(mac, [(300, 300), (360, 330), (420, 300)], pointer_type="mouse")
    wait_strokes(ipad, 1)
    copy = mac.evaluate("() => whiteboard.state.strokes.map((s) => ({ ...s, id: s.id + '-copy' }))")
    mac.evaluate("(strokes) => whiteboard.insertStrokes(strokes)", copy)
    wait_strokes(ipad, 2)
    mac.evaluate("() => whiteboard.deleteStrokes(whiteboard.state.strokes.map((s) => s.id))")
    wait_strokes(ipad, 0)
    mac.evaluate("() => whiteboard.undo()")
    wait_strokes(ipad, 2)
