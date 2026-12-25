"""白板库顶上的返回按钮（docs/backlog/018-library-back.md）：写着正在编辑的那块白板的名字，
点一下关掉白板库回到那块白板。Mac 上用鼠标，iPad 上用手指；别的设备换了白板，按钮跟着换。

后一半是 iPad 上这一条排成一行：哪种宽度都不折行，窄的时候搜索收成图标，显示方式和排序在一个菜单里。
"""

from __future__ import annotations

import pytest

from e2e.support import (
    IPAD_UA,
    LIBRARY,
    MENU,
    draw,
    finger_tap,
    gone,
    menu_pick,
    new_board,
    new_page,
    open_gallery,
    open_mac,
    open_pages,
    stroke_count,
    wait_online,
    wait_strokes,
)
from e2e.ui_check import STOPPED
from whiteboard.store import BoardStore

BACK = ".gallery.library:not(.leaving) .lib-back"
TITLE = ".gallery.library:not(.leaving) .lib-title"
CURRENT_NAME = """() => {
  const card = document.querySelector(`.board-item[data-board="${whiteboard.state.id}"] .board-name`);
  return card && (card.value || card.textContent);
}"""


def back_label(page):
    return page.text_content(f"{BACK} .lib-back-label")


def go(page, label):
    """点边栏里的一行，等标题换成它。"""
    page.click(f'.lib-side .lib-nav:has(.lib-nav-label:text-is("{label}"))')
    page.wait_for_function(
        "(label) => document.querySelector('.gallery.library:not(.leaving) .lib-title').textContent === label",
        arg=label,
    )


def test_the_back_button_returns_to_the_board_being_edited_on_the_mac(browser, server):
    mac = open_mac(browser, server.port)
    draw(mac, [(300, 300), (420, 360)])
    wait_strokes(mac, 1)
    board = mac.evaluate("() => whiteboard.state.id")
    open_gallery(mac)
    mac.wait_for_selector(BACK)
    assert back_label(mac) == mac.evaluate(CURRENT_NAME)
    assert mac.get_attribute(BACK, "aria-label") == f"返回 {back_label(mac)}"
    # 按钮在标题前面
    back_box, title_box = mac.locator(BACK).bounding_box(), mac.locator(TITLE).bounding_box()
    assert back_box["x"] + back_box["width"] <= title_box["x"]

    # 换到别的栏也在，点一下回到那块白板
    for label in ("全部白板", "回收站", "设置"):
        go(mac, label)
        mac.wait_for_selector(BACK)
    mac.click(BACK)
    gone(mac, ".gallery")
    assert mac.evaluate("() => whiteboard.state.id") == board
    assert stroke_count(mac) == 1


def test_a_long_board_name_is_cut_short_in_the_back_button(browser, server):
    mac = open_mac(browser, server.port)
    board = mac.evaluate("() => whiteboard.state.id")
    open_gallery(mac)
    mac.click(f'.board-item[data-board="{board}"]', button="right")
    menu_pick(mac, "重命名")
    mac.wait_for_function("(id) => document.activeElement.dataset.focusKey === 'name:' + id", arg=board)
    long_name = "高二物理第三章电磁感应课堂笔记和习题讲解"
    mac.keyboard.type(long_name)
    mac.keyboard.press("Enter")
    mac.wait_for_function("(name) => whiteboard.ui.boards.some(b => b.name === name)", arg=long_name)
    mac.wait_for_function(
        f"(name) => document.querySelector('{BACK} .lib-back-label').textContent === name", arg=long_name
    )
    label = mac.locator(f"{BACK} .lib-back-label")
    assert label.evaluate("(span) => span.scrollWidth > span.clientWidth")
    assert mac.locator(BACK).bounding_box()["width"] <= 220
    # 标题照样看得见
    assert mac.locator(TITLE).bounding_box()["width"] > 20


def test_the_back_button_follows_the_board_another_device_switched_to(browser, server):
    """iPad 开着白板库时 Mac 换了一块白板：按钮换成那块的名字，点它就回到那块白板。"""
    mac, ipad = open_pages(browser, server.port)
    first = ipad.evaluate("() => whiteboard.state.id")
    ipad.tap('#topleft button[aria-label="白板库"]')
    ipad.wait_for_selector(BACK)
    second = new_board(mac, "笔记")
    assert second != first
    ipad.wait_for_function("(id) => whiteboard.state.id === id", arg=second)
    ipad.wait_for_function(f"() => document.querySelector('{BACK} .lib-back-label').textContent === ({CURRENT_NAME})()")
    finger_tap(ipad, BACK)
    gone(ipad, ".gallery")
    assert ipad.evaluate("() => whiteboard.state.id") == second
    assert mac.evaluate("() => whiteboard.state.id") == second


def test_the_back_button_sits_above_the_large_title_on_the_ipad(browser, server):
    """iPad 上像系统的导航栏：返回在左上，大标题在它下面一行；按钮高 44。"""
    _mac, ipad = open_pages(browser, server.port)
    board = ipad.evaluate("() => whiteboard.state.id")
    ipad.tap('#topleft button[aria-label="白板库"]')
    ipad.wait_for_selector(BACK)
    ipad.wait_for_function("() => document.getAnimations().every(a => a.playState !== 'running')")
    back_box, title_box = ipad.locator(BACK).bounding_box(), ipad.locator(TITLE).bounding_box()
    assert back_box["y"] + back_box["height"] <= title_box["y"] + 1
    assert back_box["height"] >= 44
    finger_tap(ipad, BACK)
    gone(ipad, ".gallery")
    assert ipad.evaluate("() => whiteboard.state.id") == board


# ------------------------------------------------------------------- iPad：顶上排成一行

SHORT, LONG = "高数作业", "二〇二六年秋季学期高等数学期中复习提纲"
# 横屏、小一点的横屏、竖屏、三分之二、一半、三分之一。后两种边栏开着时占满整个窗口，看不到这一条
WINDOWS = {"横屏": (1180, 820), "小横屏": (1024, 768), "竖屏": (820, 1180), "三分之二": (678, 1024)}
SPLITS = {"一半": (507, 1024), "三分之一": (320, 1024)}
SHOW_SIDE, HIDE_SIDE = f'{LIBRARY} button[title="显示边栏"]', f'{LIBRARY} button[title="隐藏边栏"]'
SEARCH, FIND = f'{LIBRARY} input[aria-label="搜索白板"]', f'{LIBRARY} button[aria-label="搜索白板"]'
VIEW = f'{LIBRARY} header button[aria-label^="显示方式"]'
NEW = f'{LIBRARY} header button[aria-label="新建白板"]'
NAMES = f"() => [...document.querySelectorAll('{LIBRARY} main [data-board] .board-name')].map((n) => n.textContent)"

# 顶上每个看得见的控件：名字、位置，和正中往四边 21（一共 44）以内点下去算不算它的
CONTROLS = f"""() => [...document.querySelectorAll('{LIBRARY} main header :is(button, input)')]
  .filter((node) => node.checkVisibility({{ visibilityProperty: true }}))
  .map((node) => {{
    const box = node.closest('label') || node;
    const r = box.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
    const reach = [[0, 0], [-21, 0], [21, 0], [0, -21], [0, 21]];
    const missed = reach.filter(([dx, dy]) => !box.contains(document.elementFromPoint(x + dx, y + dy)));
    return {{ name: node.getAttribute('aria-label') || node.textContent, left: r.left, right: r.right, middle: y, missed }};
  }})"""


def filled(title):
    """八块白板，正在编辑的那块叫 ``title``。"""

    def prepare(config):
        store = BoardStore(config.data_dir)
        store.create_folder("高等数学")
        for name in ["第 1 讲", "第 2 讲", "作业 3", "实验报告", "第 4 讲", "错题本", title]:
            store.save_board(store.create_board(name), [])

    return prepare


def ipad_library(browser, port, size, nav="全部白板"):
    page = new_page(browser, viewport=size, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(LIBRARY)
    side(page, True)
    go(page, nav)
    return page


def side(page, shown):
    """展开或收起边栏，等它滑完。"""
    page.wait_for_function(STOPPED)
    if page.locator(SHOW_SIDE).is_visible() == shown:
        page.tap(SHOW_SIDE if shown else HIDE_SIDE)
    page.wait_for_function(STOPPED)


def in_one_row(page, width):
    """顶上的控件都在一行、不重叠、不出屏幕、手指点得到；返回它们的名字。"""
    controls = sorted(page.evaluate(CONTROLS), key=lambda one: one["left"])
    middles = [one["middle"] for one in controls]
    assert max(middles) - min(middles) < 2, f"不在一行：{controls}"
    assert controls[0]["left"] >= 0 and controls[-1]["right"] <= width, controls
    for left, right in zip(controls, controls[1:]):
        assert left["right"] <= right["left"], f"压在一起：{left} {right}"
    assert not [one for one in controls if one["missed"]], "有的点不到，或者不到 44 见方"
    return [one["name"] for one in controls]


@pytest.mark.parametrize("name", [SHORT, LONG], ids=["short", "long"])
@pytest.mark.parametrize(
    "size, shown",
    [(size, shown) for size in WINDOWS.values() for shown in (True, False)]
    + [(size, False) for size in SPLITS.values()],
    ids=lambda value: "x".join(map(str, value)) if isinstance(value, tuple) else ("side" if value else "alone"),
)
def test_the_ipad_bar_is_one_row_at_every_width(browser, make_server, size, shown, name):
    """返回、搜索、显示方式和排序、新建在同一行，大标题自己一行，左边和第一张卡片对齐。"""
    page = ipad_library(browser, make_server(prepare=filled(name)).port, size)
    side(page, shown)
    names = in_one_row(page, size[0])
    expected = [f"返回 {name}", "搜索白板", "显示方式 图标, 排序方式 修改时间", "新建白板"]
    assert names == ([] if shown else ["显示边栏"]) + expected
    title, card = (page.locator(f"{LIBRARY} main {one}").first.bounding_box() for one in (".lib-title", ".board-card"))
    assert abs(title["x"] - card["x"]) < 1
    bar = page.locator(f"{LIBRARY} main .lib-back").bounding_box()
    assert bar["y"] + bar["height"] <= title["y"] and title["y"] + title["height"] <= card["y"]
    page.tap(NEW)
    page.wait_for_selector('[role="dialog"][aria-label="新建白板"]')


@pytest.mark.webkit
def test_the_ipad_bar_follows_the_sidebar_and_the_window(browser, make_server):
    """三分之二分屏：边栏一开，右边窄了，搜索收成图标；收起来又是输入框。搜着时变窄，字还看得见。"""
    page = ipad_library(browser, make_server(prepare=filled(LONG)).port, WINDOWS["三分之二"])
    side(page, True)
    assert page.locator(FIND).is_visible() and not page.locator(SEARCH).is_visible()
    side(page, False)
    assert page.locator(SEARCH).is_visible() and not page.locator(FIND).is_visible()
    page.locator(SEARCH).tap()
    page.keyboard.type("第")
    page.wait_for_function(f"() => ({NAMES})().length === 3")
    page.set_viewport_size({"width": 507, "height": 1024})
    page.wait_for_selector(f"{LIBRARY} header button:text-is('取消')")
    assert page.input_value(SEARCH) == "第" and page.locator(SEARCH).is_visible()
    page.set_viewport_size({"width": 1180, "height": 820})
    page.wait_for_selector(NEW)
    page.wait_for_function(STOPPED)
    assert page.input_value(SEARCH) == "第"
    in_one_row(page, 1180)


@pytest.mark.webkit
@pytest.mark.parametrize("size", SPLITS.values(), ids=SPLITS)
def test_the_boards_stay_in_sight_when_the_window_narrows(browser, make_server, size):
    """全屏时开着边栏，进分屏后边栏会占满窗口：自己收起来，看得到白板。要看边栏照样打得开，别处改了名单也不收。"""
    server = make_server(prepare=filled(SHORT))
    page = ipad_library(browser, server.port, WINDOWS["横屏"])
    card = f'{LIBRARY} main .board-item:has-text("第 2 讲")'
    page.wait_for_selector(HIDE_SIDE)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.wait_for_selector(card)
    page.wait_for_function(STOPPED)
    in_one_row(page, size[0])

    side(page, True)
    mac = open_mac(browser, server.port)
    open_gallery(mac)
    mac.click(f'{LIBRARY} .lib-nav:has-text("全部白板")')
    mac.click(f'{LIBRARY} main .board-item:has-text("第 1 讲")', button="right")
    menu_pick(mac, "重命名")
    mac.keyboard.type("绪论")
    mac.keyboard.press("Enter")
    page.wait_for_selector(f'{LIBRARY} main .board-item:has-text("绪论")', state="attached")
    assert page.locator(HIDE_SIDE).is_visible() and not page.locator(card).is_visible()


def test_the_library_opens_on_the_boards_in_a_window_narrowed_since(browser, make_server):
    """全屏时开着边栏，关掉白板库，进分屏再打开：看到的是白板，不是占满窗口的边栏。"""
    page = ipad_library(browser, make_server(prepare=filled(SHORT)).port, WINDOWS["横屏"])
    page.tap(BACK)
    gone(page, ".gallery")
    page.set_viewport_size({"width": 507, "height": 1024})
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(f"{LIBRARY} main .board-item")
    assert not page.locator(HIDE_SIDE).is_visible()


@pytest.mark.webkit
@pytest.mark.parametrize("size", SPLITS.values(), ids=SPLITS)
def test_search_opens_across_the_bar_in_a_narrow_window(browser, make_server, size):
    """窄的时候点搜索图标，输入框占满这一行并且能直接打字；别处改了白板也不收起；取消就都回来。"""
    server = make_server(prepare=filled(SHORT))
    page, mac = ipad_library(browser, server.port, size), open_mac(browser, server.port)
    page.tap(FIND)
    page.wait_for_function("() => document.activeElement.getAttribute('aria-label') === '搜索白板'")
    assert in_one_row(page, size[0]) == ["搜索白板", "取消"]
    assert page.locator(SEARCH).bounding_box()["width"] > size[0] * 0.5
    page.keyboard.type("第")
    page.wait_for_function(f"() => ({NAMES})().length === 3")
    page.keyboard.type(" 4")
    page.wait_for_function(f"() => ({NAMES})().join() === '第 4 讲'")
    new_board(mac, "笔记")
    page.wait_for_function("() => __t.boards().length === 9")
    assert page.input_value(SEARCH) == "第 4" and page.evaluate(NAMES) == ["第 4 讲"]
    page.keyboard.type(" 讲")  # 还能接着打
    assert page.input_value(SEARCH) == "第 4 讲"
    page.get_by_role("button", name="取消", exact=True).tap()
    page.wait_for_function(f"() => ({NAMES})().length === 9")
    assert len(in_one_row(page, size[0])) == 5
    page.tap(FIND)
    assert page.input_value(SEARCH) == ""
    page.keyboard.press("Escape")  # 外接键盘：先收起搜索，白板库还开着
    page.wait_for_selector(FIND)
    assert page.locator(LIBRARY).is_visible()


@pytest.mark.webkit
@pytest.mark.parametrize("size", [WINDOWS["横屏"], SPLITS["三分之一"]], ids=["wide", "narrow"])
def test_view_and_sort_share_one_menu_and_are_remembered(browser, make_server, size):
    """一个菜单里换显示方式、换排序，都马上生效；重新打开页面还是选过的。最近和回收站里没有排序。"""
    page = ipad_library(browser, make_server(prepare=filled(SHORT)).port, size)

    def pick(label):
        page.tap(VIEW)
        page.locator(MENU).get_by_role("menuitemradio", name=label, exact=True).tap()
        page.wait_for_selector(MENU, state="detached")

    page.tap(VIEW)
    items = page.locator(f"{MENU} [role=menuitemradio]")
    assert items.all_inner_texts() == ["图标", "列表", "修改时间", "名称", "手动排列"]
    assert [one.get_attribute("aria-checked") for one in items.all()] == ["true", "false", "true", "false", "false"]
    shape = page.locator(MENU).bounding_box()
    assert shape["x"] >= 0 and shape["x"] + shape["width"] <= size[0]
    page.tap(VIEW)  # 再点一次收起
    page.wait_for_selector(MENU, state="detached")

    pick("名称")
    page.wait_for_function(f"() => ({NAMES})()[0] === '白板'")
    pick("列表")
    page.wait_for_selector(".lib-table")
    assert page.get_attribute(VIEW, "aria-label") == "显示方式 列表, 排序方式 名称"

    page.reload()
    wait_online(page)
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(".lib-table")
    side(page, True)
    go(page, "最近")
    side(page, False)
    assert page.get_attribute(VIEW, "aria-label") == "显示方式 列表"
    page.tap(VIEW)
    assert page.locator(f"{MENU} [role=menuitemradio]").all_inner_texts() == ["图标", "列表"]
    page.tap(VIEW)
    page.wait_for_selector(MENU, state="detached")

    # 在回收站里搜到的是全部白板，又有排序
    side(page, True)
    go(page, "回收站")
    side(page, False)
    assert page.get_attribute(VIEW, "aria-label") == "显示方式 列表"
    if page.locator(FIND).is_visible():
        return
    page.locator(SEARCH).tap()
    page.keyboard.type("第")
    page.wait_for_selector(f'{LIBRARY} [aria-label="显示方式 列表, 排序方式 名称"]')


@pytest.mark.parametrize("size", [WINDOWS["横屏"], SPLITS["三分之一"]], ids=["wide", "narrow"])
def test_the_trash_settings_and_apps_have_the_same_ipad_bar(browser, make_server, size):
    """回收站里新建的位置是清空回收站；设置里只有返回。标题都在原来的地方。"""
    page = ipad_library(browser, make_server(prepare=filled(LONG)).port, size)
    side(page, False)
    title = page.locator(TITLE).bounding_box()
    for nav, last in (("回收站", "清空回收站"), ("设置", f"返回 {LONG}")):
        side(page, True)
        go(page, nav)
        side(page, False)
        assert in_one_row(page, size[0])[-1] == last
        now = page.locator(TITLE).bounding_box()
        assert (now["x"], now["y"]) == (title["x"], title["y"])
