"""套索在屏幕上的样子（docs/backlog/029-test-audit-1218.md 第 4 项和第 7 项里的套索）。

审校改坏了几处，测试都放过去了：复制的那份和原来叠在一起、拖角以中心缩放、圈中的门槛从一半改成两成。
这里像用户一样圈、拖、按快捷键，在截图上量墨迹落在哪里；再补上原来没有测试的：每种操作撤销一步、
粘到另一块白板、打开用手指绘图后用手指圈。
"""

from __future__ import annotations

import pytest

from e2e.screen import carry, close, ink, ink_box, settle
from e2e.more import more_pick
from e2e.support import (
    LIBRARY,
    MENU,
    app_constant,
    finger_tap,
    gone,
    menu_pick,
    new_board,
    open_gallery,
    open_mac,
    open_touch,
    touch_frames,
    wait_strokes,
)
from e2e.test_lasso import (
    BUBBLE,
    INK,
    LASSO_MAC,
    OUTLINE,
    handle_centers,
    ipad_with_selection,
    mac_with_selection,
    mouse_drag,
    mouse_path,
    ring,
)

# test_lasso 的 INK 那一笔在窗口上的位置（四周留一点）；圈的虚线、选中的框和描边都不是黑的，不算墨迹
AROUND = (380, 270, 580, 360)
DUPLICATE_PX = app_constant("whiteboard/web/static/js/lasso.js", "DUPLICATE_PX")
FRAME_PAD = app_constant("whiteboard/web/static/js/selection-frame.js", "FRAME_PAD")


def points(page):
    return page.evaluate("() => JSON.stringify(whiteboard.state.strokes.map((s) => s.p))")


def wait_points(page, want):
    page.wait_for_function(
        "(want) => JSON.stringify(whiteboard.state.strokes.map((s) => s.p)) === want", arg=want, timeout=5000
    )


# ------------------------------------------------------------------- 复制、粘贴落在哪里


def test_a_duplicate_is_drawn_beside_the_original_not_on_top_of_it(browser, server):
    mac, other = mac_with_selection(browser, server)
    wide = (300, 200, 900, 640)
    before = ink_box(mac, wide)
    amount = ink(mac, wide)
    mac.keyboard.press("Meta+d")
    wait_strokes(other, 2)
    want = (before[0], before[1], before[2] + DUPLICATE_PX, before[3] + DUPLICATE_PX)
    for page, box, expected in ((mac, wide, want), (other, carry(mac, other, wide), carry(mac, other, want))):
        assert close(ink_box(page, box), expected), (ink_box(page, box), expected)
        assert ink(page, box) > amount * 1.6, "多出来的那份和原来叠在一起，看不出来"


def test_the_ipad_menu_duplicates_beside_the_original(browser, server):
    mac, ipad = ipad_with_selection(browser, server)

    def drawn():
        # 操作条在选区下方，图标和字也是深色的：只量它上面的部分
        return ink_box(ipad, (300, 260, 900, int(ipad.locator(BUBBLE).bounding_box()["y"]) - 2))

    before = drawn()
    finger_tap(ipad, f'{BUBBLE} button:has-text("复制")', hold_ms=80)
    wait_strokes(mac, 2)
    ipad.wait_for_selector(BUBBLE, state="visible")
    after = drawn()  # 右边和下边各多出一截
    assert abs(after[2] - before[2] - DUPLICATE_PX) <= 2 and abs(after[3] - before[3] - DUPLICATE_PX) <= 2


def test_command_v_pastes_under_the_pointer(browser, server):
    mac, other = mac_with_selection(browser, server)
    size = ink_box(mac, AROUND)
    mac.keyboard.press("Meta+c")
    mac.mouse.move(800, 560)
    mac.keyboard.press("Meta+v")
    wait_strokes(other, 2)
    spot = (640, 440, 960, 680)
    for page, box, at in (
        (mac, spot, (800, 560)),
        (other, carry(mac, other, spot), carry(mac, other, (800, 560, 801, 561))[:2]),
    ):
        pasted = ink_box(page, box)
        assert pasted is not None, "指针那里没有贴出来"
        assert abs((pasted[0] + pasted[2]) / 2 - at[0]) <= 4 and abs((pasted[1] + pasted[3]) / 2 - at[1]) <= 4
        assert abs((pasted[2] - pasted[0]) - (size[2] - size[0])) <= 2  # 原来多大贴出来就多大
    assert close(ink_box(mac, AROUND), size)  # 原来那一笔还在


def test_right_click_on_empty_paper_pastes_there(browser, server):
    mac, other = mac_with_selection(browser, server)
    mac.mouse.click(480, 315, button="right")
    menu_pick(mac, "拷贝")
    mac.mouse.click(860, 600, button="right")
    mac.wait_for_selector(MENU)
    menu_pick(mac, "粘贴")
    wait_strokes(other, 2)
    gone(mac, ".menu")
    pasted = ink_box(mac, (700, 500, 1000, 700))
    assert abs((pasted[0] + pasted[2]) / 2 - 860) <= 4 and abs((pasted[1] + pasted[3]) / 2 - 600) <= 4


def test_ink_copied_on_one_board_pastes_on_another(browser, server):
    """剪贴板在这个页面里：拷贝、换一块白板、⌘V，贴在指针处；原来那块不动。"""
    mac, other = mac_with_selection(browser, server)
    first = mac.evaluate("() => whiteboard.state.id")
    size = ink_box(mac, AROUND)
    mac.keyboard.press("Meta+c")
    second = new_board(mac, "大白板")
    other.wait_for_function("(id) => whiteboard.state.id === id", arg=second)
    assert ink(mac, (200, 150, 1000, 700)) == 0
    mac.mouse.move(600, 400)
    mac.keyboard.press("Meta+v")
    wait_strokes(other, 1)
    around = (440, 300, 760, 500)
    for page, box in ((mac, around), (other, carry(mac, other, around))):
        pasted = ink_box(page, box)
        assert pasted and abs((pasted[2] - pasted[0]) - (size[2] - size[0])) <= 2
    # 回到原来那块：还是一笔
    mac.bring_to_front()
    open_gallery(mac)
    mac.dblclick(f'{LIBRARY} .board-item[data-board="{first}"]')
    mac.wait_for_function("(id) => whiteboard.state.id === id", arg=first)
    gone(mac, ".gallery")
    wait_strokes(mac, 1)
    assert ink(mac, (200, 150, 1000, 700)) > 0


# ------------------------------------------------------------------- 拖角


@pytest.mark.parametrize("corner", ["bottom right", "top left"])
def test_the_opposite_corner_stays_put_while_a_corner_is_dragged(browser, server, corner):
    """拖一个角，对面那个角不动：不是绕着中心放大。拖动中和松手后都量，两块屏幕都量。

    圆点画在笔迹外面固定 FRAME_PAD 个像素的地方（selection-frame.js），缩放以圆点为准：放大 k 倍时笔迹离
    圆点变成 k 倍，圆点再往外 FRAME_PAD 个像素，所以对角的圆点和笔迹会挪 FRAME_PAD × (k − 1) 个像素。这里只容许这么多。
    """
    mac, other = mac_with_selection(browser, server)
    wide = (150, 150, 1000, 700)
    before = ink_box(mac, wide)
    corners = handle_centers(mac)
    if corner == "bottom right":
        still, (hx, hy), step = 0, corners[3], (150, 60)
    else:
        still, (hx, hy), step = 3, corners[0], (-150, -60)
    mac.mouse.move(hx, hy)
    mac.mouse.down()
    mac.mouse.move(hx + step[0], hy + step[1], steps=8)
    settle(mac)
    now = handle_centers(mac)
    slack = FRAME_PAD * ((now[3][0] - now[0][0]) / (corners[3][0] - corners[0][0])) + 2
    held = now[still]
    assert max(abs(held[0] - corners[still][0]), abs(held[1] - corners[still][1])) <= slack, "拖着的时候对角在动"
    data = points(other)
    mac.mouse.up()
    other.wait_for_function(
        "(was) => JSON.stringify(whiteboard.state.strokes.map((s) => s.p)) !== was", arg=data, timeout=5000
    )
    after = ink_box(mac, wide)
    there = ink_box(other, carry(mac, other, wide))
    was = carry(mac, other, before)
    grown = (after[2] - after[0]) / (before[2] - before[0])
    assert grown > 1.4
    near, far = (0, 2) if corner == "bottom right" else (2, 0)
    for now, then in ((after, before), (there, was)):
        assert abs(now[near] - then[near]) <= slack, (now, then)
        assert abs(now[far] - then[far]) > 60, (now, then)


# ------------------------------------------------------------------- 圈中的门槛


@pytest.mark.parametrize("fraction, picked", [(0.4, False), (0.6, True)])
def test_a_loop_takes_a_stroke_when_more_than_half_of_it_is_inside(browser, server, fraction, picked):
    mac = open_mac(browser, server.port)
    mac.mouse.move(400, 400)
    mac.mouse.down()
    mac.mouse.move(800, 400, steps=80)  # 匀着走，点就匀着排
    mac.mouse.up()
    wait_strokes(mac, 1)
    mac.click(LASSO_MAC)
    edge = 400 + 400 * fraction
    mouse_path(mac, [(360, 340), (edge, 340), (edge, 460), (360, 460), (360, 342)])
    settle(mac)
    assert (mac.locator(OUTLINE).count() == 1) is picked
    # 圈中了按 ⌫ 整笔删掉，没圈中就还在（不用拖来试：Mac 上按住没选中的笔迹也能拖走它）
    mac.keyboard.press("Backspace")
    settle(mac)
    left = ink_box(mac, (380, 380, 820, 420))
    assert (left is None) is picked


# ------------------------------------------------------------------- 撤销


def test_each_lasso_action_is_undone_in_one_step(browser, server):
    """拖角缩放、复制、粘贴、剪切、删除：每种操作按一次 ⌘Z 就回到操作之前，两块屏幕都一样。"""
    mac, other = mac_with_selection(browser, server)
    wide = (150, 150, 1000, 700)
    wide_other = carry(mac, other, wide)
    start = points(mac)
    on_mac, on_other = ink_box(mac, wide), ink_box(other, wide_other)

    def scale():
        *_, (hx, hy) = handle_centers(mac)
        mouse_drag(mac, (hx, hy), (hx + 120, hy + 50))

    def paste():
        mac.keyboard.press("Meta+c")
        mac.mouse.move(800, 560)
        mac.keyboard.press("Meta+v")

    actions = [
        ("缩放", scale),
        ("复制", lambda: mac.keyboard.press("Meta+d")),
        ("粘贴", paste),
        ("剪切", lambda: mac.keyboard.press("Meta+x")),
        ("删除", lambda: mac.keyboard.press("Backspace")),
    ]
    for name, act in actions:
        mac.bring_to_front()
        if mac.locator(OUTLINE).count() == 0:
            mouse_path(mac, ring(480, 315, 130))
            mac.wait_for_selector(OUTLINE, state="visible")
        act()
        other.wait_for_function(
            "(was) => JSON.stringify(whiteboard.state.strokes.map((s) => s.p)) !== was", arg=start, timeout=5000
        )
        assert not close(ink_box(other, wide_other), on_other), f"{name}：另一台的屏幕没有变"
        mac.bring_to_front()
        mac.keyboard.press("Meta+z")
        wait_points(other, start)
        wait_points(mac, start)
        assert close(ink_box(other, wide_other), on_other), f"{name}：撤销之后另一台的屏幕不对"
        assert close(ink_box(mac, wide), on_mac), f"{name}：撤销之后 Mac 的屏幕不对"
        # 清掉选区，下一轮重新圈
        mac.bring_to_front()
        mac.keyboard.press("Escape")
        mac.wait_for_selector(OUTLINE, state="detached")


# ------------------------------------------------------------------- 手指圈


def test_a_finger_draws_the_loop_when_draw_with_finger_is_on(browser, server):
    """默认手指在白板上是拖动；打开「用手指绘图」之后，拿着套索手指也能圈，圈中了照样出操作条。"""
    pad = open_touch(browser, server.port)
    more_pick(pad, "用手指绘图")
    touch_frames(pad, [((x, y),) for x, y in INK], gap_ms=20)
    wait_strokes(pad, 1)
    pad.tap('#toolbar button[aria-label="套索"], #toolbar button[aria-label="选择"]')
    before = pad.evaluate("() => __t.view()")
    touch_frames(pad, [((x, y),) for x, y in ring(480, 315, 130)], gap_ms=5)
    pad.wait_for_selector(OUTLINE, state="visible")
    pad.wait_for_selector(BUBBLE, state="visible")
    assert pad.evaluate("() => __t.view()") == before  # 白板没有跟着手指走
    finger_tap(pad, f'{BUBBLE} button:has-text("删除")', hold_ms=80)
    wait_strokes(pad, 0)
    assert ink(pad, AROUND) == 0
