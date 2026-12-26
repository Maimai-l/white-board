"""2026-12-22 独立审校找出的测试缺口：Mac 的选择工具、文字、白板库和权限开关。

每一条都是把实现改坏、原有的测试照样全过的行为（做法见 docs/design/test-audit.zh-CN.md）。只看屏幕上画的东西和
另一台设备上收到的结果。断线和同步的缺口在 test_audit_1222_offline.py。
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from e2e.screen import count, shot
from e2e.support import LIBRARY, board_menu, gone, menu_pick, open_gallery, open_pages, wait_online, wait_strokes
from e2e.test_library_settings import native_mac
from e2e.test_mac_library import CARD, NOON, SHOWN, as_list, at, box, card, go, library, open_at, seeded
from e2e.test_mac_select import (
    EDITOR,
    FIRST,
    FRAME,
    HOVER,
    ON_FIRST,
    ON_SECOND,
    OUTLINE,
    SECOND,
    STRIP,
    TOOL,
    middle,
    mouse_path,
    note,
    strokes,
    text_box,
    text_of,
    two_strokes,
    with_text,
)

expect = pytest.importorskip("playwright.sync_api").expect

SIZE = f'{STRIP} button[aria-label^="字号"]'
BOLD = f'{STRIP} button[aria-label="粗体"]'


# ------------------------------------------------------------------- 点到的是哪一个


def test_text_under_a_highlighter_can_still_be_clicked(browser, server):
    """荧光笔又宽又常常盖在字上：点字选中的是字，点旁边露出来的荧光笔才是荧光笔。"""
    mac, other = with_text(browser, server)
    x0, y0, x1, y1 = text_box(mac)
    row = (y0 + y1) / 2
    mac.click(TOOL.format("荧光笔"))
    mouse_path(mac, [(x0 - 120, row), (x1 + 40, row)], steps=10)
    wait_strokes(other, 2)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(*middle((x0, y0, x1, y1)))
    mac.wait_for_selector(FRAME, state="visible")
    assert mac.locator(OUTLINE).count() == 0
    mac.mouse.click(x0 - 80, row)
    mac.wait_for_selector(OUTLINE, state="visible")
    assert note(mac) == "已选 1 项"
    assert mac.is_hidden(FRAME)


def test_the_top_one_of_two_crossing_strokes_is_picked(browser, server):
    mac, other = open_pages(browser, server.port)
    mouse_path(mac, [(300, 300), (500, 400)], steps=8)
    mouse_path(mac, [(300, 400), (500, 300)], steps=8)
    wait_strokes(other, 2)
    below, above = (stroke["id"] for stroke in strokes(other))
    mac.click(TOOL.format("选择"))
    mac.mouse.click(400, 350)
    mac.wait_for_selector(OUTLINE, state="visible")
    mac.keyboard.press("Backspace")
    wait_strokes(other, 1)
    assert strokes(other)[0]["id"] == below, f"删掉的是压在下面的那一笔，上面的 {above} 还在"


def test_the_outline_leaves_when_what_was_under_the_pointer_is_gone(browser, server):
    """指针没动、底下的东西没了（撤销）：描边跟着消失，不留在空白处。"""
    mac, other = two_strokes(browser, server)
    mac.mouse.move(*ON_SECOND)
    mac.wait_for_selector(HOVER, state="visible")
    mac.keyboard.press("ControlOrMeta+z")
    wait_strokes(other, 1)
    mac.wait_for_selector(HOVER, state="hidden")


# ------------------------------------------------------------------- 选好几个


def around(points, pad=40):
    """绕着 ``points`` 圈一圈的路径。"""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x0, y0, x1, y1 = min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def test_a_loop_drawn_with_shift_adds_to_the_selection(browser, server):
    mac, other = two_strokes(browser, server)
    mac.mouse.click(*ON_FIRST)
    mac.wait_for_selector(OUTLINE, state="visible")
    mac.keyboard.down("Shift")
    mouse_path(mac, around(SECOND), steps=8)
    mac.keyboard.up("Shift")
    mac.wait_for_function(f"() => document.querySelector('{STRIP} .strip-note')?.textContent === '已选 2 项'")
    mac.click(f'{STRIP} button[aria-label="删除"]')
    wait_strokes(other, 0)


def both_selected(browser, server):
    mac, other = two_strokes(browser, server)
    mouse_path(mac, around(FIRST + SECOND), steps=8)
    mac.wait_for_selector(OUTLINE, state="visible")
    assert note(mac) == "已选 2 项"
    return mac, other


def test_a_click_between_the_selected_strokes_lets_go(browser, server):
    mac, _ = both_selected(browser, server)
    mac.mouse.click(350, 390)  # 两笔中间的空白，在选区的框里
    mac.wait_for_selector(OUTLINE, state="detached")
    assert mac.is_hidden(STRIP)


def test_a_right_click_on_one_of_several_keeps_them_all(browser, server):
    mac, other = both_selected(browser, server)
    mac.mouse.click(*ON_FIRST, button="right")
    menu_pick(mac, "删除")
    wait_strokes(other, 0)


# ------------------------------------------------------------------- 文字框

CORNERS = {"nw": (0, 1), "ne": (2, 1), "sw": (0, 3), "se": (2, 3)}
OPPOSITE = {"nw": "se", "ne": "sw", "sw": "ne", "se": "nw"}


def corner(frame, name):
    x, y = CORNERS[name]
    return frame[x], frame[y]


@pytest.mark.webkit
@pytest.mark.parametrize("name", list(CORNERS))
def test_every_corner_of_the_text_scales_it_from_the_opposite_one(browser, server, name):
    mac, other = with_text(browser, server)
    before = text_box(mac)
    mac.mouse.click(*middle(before))
    mac.wait_for_selector(FRAME, state="visible")
    fs = text_of(other)["fs"]
    grab, still = corner(before, name), corner(before, OPPOSITE[name])
    # 沿对角线拖到两倍大
    mouse_path(mac, [grab, (2 * grab[0] - still[0], 2 * grab[1] - still[1])], steps=8)
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.8", arg=fs)
    assert abs(text_of(other)["fs"] / fs - 2) < 0.1
    after = text_box(mac)
    assert max(abs(a - b) for a, b in zip(corner(after, OPPOSITE[name]), still)) <= 1.5, "对面那个角动了"


def test_text_cannot_be_shrunk_until_it_disappears(browser, server):
    mac, other = with_text(browser, server)
    before = text_box(mac)
    mac.mouse.click(*middle(before))
    mac.wait_for_selector(FRAME, state="visible")
    fs = text_of(other)["fs"]
    # 右下角一直拖过左上角
    mouse_path(mac, [corner(before, "se"), (before[0] - 100, before[1] - 60)], steps=8)
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs < fs", arg=fs)
    x0, y0, x1, y1 = text_box(mac)
    assert ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 > 20, "缩得看不见了"


def test_a_box_another_device_is_editing_cannot_be_scaled(browser, server):
    mac, other = with_text(browser, server)
    frame = text_box(mac)
    mac.mouse.click(*middle(frame))
    mac.wait_for_selector(FRAME, state="visible")
    fs = text_of(mac)["fs"]
    # 另一台开始改这个框
    other.tap('#toolbar button[title="文字"]')
    spot = middle(text_box(other))
    other.touchscreen.tap(*spot)
    other.touchscreen.tap(*spot)
    other.wait_for_selector(EDITOR, state="visible")
    mac.wait_for_selector("#ui .text-lock:has-text('正在编辑')")
    x, y = corner(frame, "se")
    mac.mouse.move(x, y)
    mac.mouse.down()
    mac.mouse.move(x + 200, y + 60, steps=6)
    assert text_of(mac)["fs"] == fs  # 拖动时屏幕上就没变
    mac.mouse.up()
    other.keyboard.type("改")
    mac.wait_for_function("() => whiteboard.state.strokes[0].x.includes('改')")
    assert text_of(mac)["fs"] == text_of(other)["fs"] == fs


def test_scaling_a_wrapped_box_keeps_its_lines(browser, server):
    """在哪里换行由写字的那台设备定（字体不同，量出来差一点点）。别的设备放大它，行不能断到别处去。"""
    line = "物体的加速度与所受合力成正比，与质量成反比"
    mac, other = with_text(browser, server, line, at=(500, 300))
    x0, y0, x1, y1 = text_box(mac)
    mac.mouse.click(*middle((x0, y0, x1, y1)))
    mouse_path(mac, [(x1, (y0 + y1) / 2), (x0 + (x1 - x0) * 0.6, (y0 + y1) / 2)], steps=8)
    other.wait_for_function("() => (whiteboard.state.strokes[0].br || []).length === 1")
    # 另一台的字宽一点，第一行少放一个字
    breaks = [text_of(other)["br"][0] - 1]
    other.evaluate(
        "(br) => whiteboard.updateStrokes([{ ...JSON.parse(JSON.stringify(whiteboard.state.strokes[0])), br }])", breaks
    )
    mac.wait_for_function("(at) => whiteboard.state.strokes[0].br[0] === at", arg=breaks[0])
    fs = text_of(other)["fs"]
    x0, y0, x1, y1 = text_box(mac)
    mouse_path(mac, [(x1, y1), (x1 + (x1 - x0) * 0.5, y1 + (y1 - y0) * 0.5)], steps=8)
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.3", arg=fs)
    assert text_of(other)["br"] == text_of(mac)["br"] == breaks


def test_the_bold_choice_is_remembered_after_a_reload(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TOOL.format("文字"))
    mac.click(BOLD)
    mac.reload()
    wait_online(mac)
    mac.click(TOOL.format("文字"))
    mac.wait_for_selector(f'{BOLD}[aria-pressed="true"]')
    mac.mouse.click(500, 400)
    mac.keyboard.type("标题")
    mac.keyboard.press("Escape")
    other.wait_for_function("() => (whiteboard.state.strokes[0] || {}).x === '标题'")
    assert text_of(other)["b"] == [0, 2]


def test_the_size_in_the_strip_follows_the_zoom(browser, server):
    """没有框时选项条上是下一个新框的字号：放大之后新写的字在白板上更小，那个数跟着变小。"""
    mac, _ = open_pages(browser, server.port)
    mac.click(TOOL.format("文字"))
    size = int(mac.locator(SIZE).inner_text())
    mac.click('#topbar button[aria-label="放大"]')
    mac.click('#topbar button[aria-label="放大"]')
    mac.wait_for_function(
        "([sel, size]) => Number(document.querySelector(sel).textContent) < size * 0.8", arg=[SIZE, size]
    )


def test_turning_the_text_tool_off_lets_go_of_the_selected_text(browser, server):
    mac, _ = with_text(browser, server)
    mac.mouse.click(*middle(text_box(mac)))
    mac.wait_for_selector(FRAME, state="visible")
    mac.click('#topbar button[aria-label="白板设置"]')
    assert mac.is_visible(FRAME)
    mac.click('.panel-settings [role="switch"][aria-label="文字工具"]')
    mac.wait_for_selector(TOOL.format("文字"), state="hidden")
    mac.wait_for_selector(FRAME, state="hidden")
    assert mac.is_hidden(SIZE)


# ------------------------------------------------------------------- 白板库


@pytest.mark.webkit
@pytest.mark.parametrize("view", ["grid", "list"])
def test_a_board_shows_its_ink_in_the_library(browser, make_server, view):
    """卡片和列表里那一格是白板的缩略图：写了字的看得见墨迹，空白的没有。"""
    mac = open_at(browser, make_server(prepare=seeded()))
    for y in range(200, 620, 40):
        mouse_path(mac, [(300, y), (900, y + 20)])
    wait_strokes(mac, 11)
    board = mac.evaluate("() => whiteboard.state.id")
    with mac.expect_event("requestfinished", lambda request: f"/api/thumb/{board}" in request.url):
        open_gallery(mac)
    go(mac, "全部白板")
    if view == "list":
        as_list(mac)

    def inked(name):
        frame = box(mac, f"{card(name)} .board-card")
        # 边框不算
        inner = (frame["x"] + 3, frame["y"] + 3, frame["x"] + frame["width"] - 3, frame["y"] + frame["height"] - 3)
        return count(shot(mac, inner), lambda r, g, b: r + g + b < 720)

    assert inked("力学笔记") > inked("苯的硝化") + 20


@pytest.mark.webkit
def test_the_library_shortcuts_find_import_and_trash(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    with mac.expect_file_chooser():
        mac.keyboard.press("ControlOrMeta+i")
    mac.click(card("苯的硝化"))
    mac.keyboard.press("ControlOrMeta+Backspace")
    mac.wait_for_function(f"() => !({SHOWN})().includes('苯的硝化')")
    go(mac, "回收站")
    assert mac.evaluate(SHOWN) == ["苯的硝化"]
    go(mac, "全部白板")
    mac.keyboard.press("ControlOrMeta+f")
    mac.keyboard.type("余弦")
    mac.wait_for_function(f"() => ({SHOWN})().join() === '正弦和余弦'")


def test_a_board_can_be_moved_into_a_new_folder_from_its_menu(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    board_menu(mac)
    name = mac.evaluate(SHOWN)[0]
    menu_pick(mac, "新建文件夹")
    # 新文件夹的名字直接能改
    mac.wait_for_function("() => document.activeElement.matches('.lib-side input')")
    mac.keyboard.press("ControlOrMeta+a")
    mac.keyboard.type("竞赛")
    mac.keyboard.press("Enter")
    go(mac, "竞赛")
    mac.wait_for_function(f"(name) => ({SHOWN})().join() === name", arg=name)


def test_the_trash_shows_when_a_board_was_deleted_on_its_card(browser, make_server):
    """图标视图里，回收站的卡片上是删除的时间，不是最后修改的时间。"""

    def prepare(config):
        from whiteboard.store import BoardStore

        seeded()(config)
        store = BoardStore(config.data_dir)
        meta = next(dict(m) for m in store.list_metas() if m["name"] == "期中复习提纲")  # 12 天前改的
        meta["data"] = {**(meta.get("data") or {}), "trashed": (NOON - timedelta(hours=2)).timestamp()}
        store.save_board(meta, [])

    mac = library(browser, make_server(prepare=prepare), nav="回收站")
    assert mac.evaluate(SHOWN) == ["期中复习提纲"]
    assert mac.locator(f"{CARD} .board-date").inner_text() == "10:00"


def test_the_groups_are_right_the_moment_the_window_comes_back(browser, make_server):
    """Mac 睡过了零点：窗口一回到前台，「今天」马上按新的日期分，不用等下一次定时看。"""
    boards = [("昨晚写的", "", "board", at(2026, 12, 22, 21, 0))]
    mac = library(browser, make_server(prepare=seeded(boards, folders=())), now=at(2026, 12, 22, 22, 0))
    title = f"{LIBRARY} main .lib-section-title"
    assert mac.locator(title).inner_text() == "今天"
    mac.clock.set_system_time(at(2026, 12, 23, 9, 0))
    mac.evaluate("() => dispatchEvent(new Event('focus'))")
    mac.wait_for_function("(s) => document.querySelector(s).textContent === '本周'", arg=title, timeout=5000)


def test_only_a_name_that_is_cut_short_is_repeated_in_a_tip(browser, make_server):
    long = "高三第一轮复习：匀变速直线运动的规律与追及相遇问题总结（含例题）"
    boards = [("导数", "", "board", timedelta(hours=1)), (long, "", "board", timedelta(hours=2))]
    mac = library(browser, make_server(prepare=seeded(boards, folders=())), nav="全部白板")
    mac.hover(f"{card('导数')} .board-name")
    mac.clock.run_for(3000)
    assert mac.locator(".tipbox").count() == 0
    mac.hover(f"{card(long)} .board-name")
    mac.clock.run_for(3000)
    assert mac.locator(".tipbox").inner_text() == long


# ------------------------------------------------------------------- 权限开关


@pytest.mark.webkit
@pytest.mark.parametrize("place", ["panel", "library"])
def test_a_permission_can_be_turned_off_again(browser, server, place):
    mac = native_mac(browser, server.port)
    if place == "panel":
        mac.click('#topbar button[aria-label="白板设置"]')
        row = '.panel-settings .perm-row:has-text("管理白板")'
    else:
        open_gallery(mac)
        go(mac, "设置")
        row = '.lib-settings .perm-row:has-text("管理白板")'
    switch = mac.locator(f'{row} [role="switch"]')
    for on in (True, False):
        mac.click(row)
        mac.wait_for_function("(on) => String(__asked.set_remote_permission?.at(-1)) === `manage,${on}`", arg=on)
        expect(switch).to_be_checked(checked=on)
    # 重新打开这一段还是关着
    if place == "panel":
        mac.keyboard.press("Escape")
        gone(mac, ".panel")
        mac.click('#topbar button[aria-label="白板设置"]')
    else:
        go(mac, "回收站")
        go(mac, "设置")
    expect(switch).to_be_checked(checked=False)
