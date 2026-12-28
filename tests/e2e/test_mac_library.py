"""Mac 的白板库（docs/backlog/025-mac-ui-excalidraw.md 第五步）：侧栏、顶上一条、卡片和列表、新建、菜单。

照 2026-12-21 的原型：侧栏 220，行高 28，选中的那行是灰底；新建白板是弹出面板里的三行；右键菜单里直接列着
文件夹。这里量原型里能量出来的数，再查「最近」按这台 Mac 的日期分组、开着跨过午夜会不会跟着变。
文件夹、回收站、多选、拖动这些原有的行为在 test_gallery.py。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from whiteboard import titlebar

from e2e.screen import shot
from e2e.support import LIBRARY, MENU, board_menu, folder_row, gone, menu_pick, open_gallery, prepare, wait_online
from e2e.ui_check import still

QUIET = "() => document.getAnimations().every((a) => a.playState !== 'running')"
ZONE = "Asia/Shanghai"
NOON = datetime(2026, 12, 22, 12, 0, tzinfo=ZoneInfo(ZONE))
ACCENT = {"light": (0, 122, 255), "dark": (10, 132, 255)}
NEW = f'{LIBRARY} header button:has-text("新建白板")'
SORT = f'{LIBRARY} header button[aria-label^="排序方式"]'
PANEL = '[aria-label="新建白板"]:not(button):not(.leaving)'
SEARCH = f'{LIBRARY} input[aria-label="搜索白板"]'
CARD = f"{LIBRARY} main [data-board]"
SHOWN = f"() => [...document.querySelectorAll('{CARD} .board-name')].map((n) => n.textContent)"
# 每个小标题和它下面那几块白板的名字，按画出来的先后
GROUPS = f"""() => {{
  const out = [];
  for (const node of document.querySelectorAll('{LIBRARY} main :is(.lib-section-title, .lib-row-group, .board-name)')) {{
    if (node.matches('.board-name')) out[out.length - 1].push(node.textContent);
    else out.push([node.textContent]);
  }}
  return out;
}}"""
# 名字、文件夹、种类、修改时间（正午往前多久）
BOARDS = [
    ("力学笔记", "物理", "board", timedelta(hours=1)),
    ("匀变速直线运动", "物理", "board", timedelta(hours=3)),
    ("导数的几何意义", "数学", "note", timedelta(days=1)),
    ("正弦和余弦", "数学", "note", timedelta(days=4)),
    ("期中复习提纲", "", "note", timedelta(days=12)),
    ("苯的硝化", "", "board", timedelta(days=20)),
]


def seeded(boards=BOARDS, folders=("物理", "数学"), trashed=(), current=0):
    """摆好数据的 ``prepare``：这些白板、文件夹，``trashed`` 里的名字在回收站。``boards`` 里第四项是离正午多久，
    或者直接是一个时刻。"""

    def run(config):
        from whiteboard.store import BoardStore

        store = BoardStore(config.data_dir)
        for name in folders:
            store.create_folder(name)
        ids = []
        for name, folder, kind, when in boards:
            stamp = (NOON - when if isinstance(when, timedelta) else when).timestamp()
            meta = dict(store.get_meta(store.create_board(name, make_current=False, kind=kind)["id"]))
            meta.update(updated=stamp, created=stamp)
            meta["data"] = dict(meta.get("data") or {})
            if folder:
                meta["data"]["folder"] = folder
            if name in trashed:
                meta["data"]["trashed"] = stamp
            store.save_board(meta, [])
            ids.append(meta["id"])
        store.set_current(ids[current])
        # 第一次打开时自动建的那块空白板用不着
        for meta in store.list_metas():
            if meta["id"] not in ids:
                store.delete_board(meta["id"])

    return run


def open_at(browser, server, *, now=NOON, size=(1280, 800), theme="light", inset=False, zone=ZONE):
    """Mac 的页面，页面里的时钟停在 ``now``。"""
    context = browser.new_context(
        viewport={"width": size[0], "height": size[1]}, color_scheme=theme, timezone_id=zone, locale="zh-CN"
    )
    mac = prepare(context.new_page())
    mac.clock.install(time=now)
    mac.goto(f"http://127.0.0.1:{server.port}/?role=mac{'&window=inset' if inset else ''}")
    wait_online(mac)
    return mac


def library(browser, server, nav="最近", **kwargs):
    mac = open_at(browser, server, **kwargs)
    open_gallery(mac)
    go(mac, nav)
    mac.wait_for_function(QUIET)
    return mac


def row(label):
    return f'{LIBRARY} nav button:has(:text-is("{label}"))'


def go(page, label):
    page.click(row(label))
    page.wait_for_function(f"(t) => document.querySelector('{LIBRARY} h1:last-of-type').textContent === t", arg=label)


def as_list(page):
    page.click(f'{LIBRARY} [aria-label="以列表显示"]')
    page.wait_for_selector(f'{LIBRARY} main [role="columnheader"]')


def card(name):
    return f'{CARD}:has(.board-name:text-is("{name}"))'


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def right(shape):
    return shape["x"] + shape["width"]


def bottom(shape):
    return shape["y"] + shape["height"]


def middle(shape):
    return shape["y"] + shape["height"] / 2


def pixel(page, x, y):
    x, y = round(x), round(y)
    return shot(page, (x, y, x + 1, y + 1)).getpixel((0, 0))


def close_to(a, b, slack=3):
    return all(abs(x - y) <= slack for x, y in zip(a, b))


def style(page, selector, name):
    return page.locator(selector).first.evaluate("(n, name) => getComputedStyle(n)[name]", name)


def tip(page):
    node = page.wait_for_selector(".tipbox")
    return node.evaluate("(n) => [n.firstChild.textContent, n.querySelector('kbd')?.textContent || '']")


# ------------------------------------------------------------------- 侧栏


def test_the_sidebar_has_the_measures_of_the_prototype(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    side = box(mac, f"{LIBRARY} nav")
    recent, every = box(mac, row("最近")), box(mac, row("全部白板"))
    assert side["width"] == 220
    assert recent["height"] == every["height"] == 28 and every["y"] - recent["y"] == 28
    assert recent["x"] == 10 and recent["y"] == 52
    # 选中的那行是灰底，字还是正文的颜色；图标才是强调色
    assert close_to(pixel(mac, every["x"] + 4, every["y"] + 4), (220, 220, 222))
    assert style(mac, row("全部白板"), "color") == style(mac, row("最近"), "color") == "rgb(29, 29, 31)"
    # 回收站和设置贴着底边
    assert bottom(box(mac, row("设置"))) == 790


def test_the_back_button_sits_beside_the_window_buttons(browser, make_server):
    """红绿灯在侧栏顶上，返回按钮挨着它；名字再长也不出侧栏，那一条还能拖动窗口。"""
    boards = [("高二物理第三章电磁感应课堂笔记和习题讲解", "", "board", timedelta(hours=1))]
    mac = library(browser, make_server(prepare=seeded(boards)), inset=True)
    back = f'{LIBRARY} [aria-label^="返回"]'
    shape = box(mac, back)
    # 绿灯画到 78（titlebar.py），再往左就压着它、点不到；和它留出 12
    lights = titlebar.light_origins([(14, 16)] * 3)
    assert lights[-1][0] + 14 == 78
    assert 90 <= shape["x"] <= 94 and right(shape) <= 212
    assert shape["height"] == 28 and abs(middle(shape) - 26) <= 1
    mac.hover(back)
    assert tip(mac)[0] == "返回 高二物理第三章电磁感应课堂笔记和习题讲解"
    drags = "([x, y]) => document.elementFromPoint(x, y).matches('.pywebview-drag-region')"
    assert mac.evaluate(drags, [36, 26]) and mac.evaluate(drags, [500, 8])
    mac.click(back)
    gone(mac, ".gallery")


# ------------------------------------------------------------------- 顶上一条


def test_the_top_bar_has_plain_buttons_in_the_order_of_the_prototype(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    head = box(mac, f"{LIBRARY} header")
    assert (head["y"], head["height"], head["x"]) == (0, 52, 220)
    # 和白板的顶栏一样的底色，底下一道线
    assert close_to(pixel(mac, 700, 6), (248, 248, 249), 1)
    grid, rows = box(mac, '[aria-label="以图标显示"]'), box(mac, '[aria-label="以列表显示"]')
    sort, search, new = box(mac, SORT), box(mac, f"{LIBRARY} header label"), box(mac, NEW)
    assert (
        right(grid) <= rows["x"] and right(rows) < sort["x"] and right(sort) < search["x"] and right(search) < new["x"]
    )
    assert [shape["height"] for shape in (grid, rows, sort, search, new)] == [28] * 5
    assert search["width"] == 190 and right(new) == 1268
    # 新建白板是普通按钮，没有蓝底
    assert close_to(pixel(mac, new["x"] + 3, new["y"] + 14), (248, 248, 249), 1)
    # 现在的显示方式是灰底那个
    assert close_to(pixel(mac, grid["x"] + 3, grid["y"] + 14), (227, 227, 228))
    assert mac.get_attribute('[aria-label="以图标显示"]', "aria-checked") == "true"
    assert mac.get_attribute('[aria-label="以列表显示"]', "aria-checked") == "false"


def test_the_buttons_say_what_they_do_when_hovered(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    for selector, text in (
        ('[aria-label="以列表显示"]', "以列表显示"),
        (SORT, "排序方式 修改时间"),
        ('[aria-label="新建文件夹"]', "新建文件夹"),
    ):
        mac.hover(f"{selector}")
        mac.wait_for_function("(t) => document.querySelector('.tipbox')?.textContent.startsWith(t)", arg=text)
        # 不再叠一个系统的提示
        assert mac.locator(selector).first.evaluate("(n) => !n.closest('[title]')")


def test_the_sort_menu_hangs_from_an_icon_and_only_where_it_counts(browser, make_server):
    """最近按时间分组、搜索结果按时间排，用不着排序按钮；全部白板和文件夹里有。"""
    mac = library(browser, make_server(prepare=seeded()))
    assert not mac.is_visible(SORT)
    go(mac, "全部白板")
    button = box(mac, SORT)
    assert button["width"] == 30
    mac.click(SORT)
    mac.wait_for_function(QUIET)
    menu = box(mac, MENU)
    assert abs(right(menu) - right(button)) <= 1 and menu["y"] >= bottom(button)
    assert mac.locator(f'{MENU} [aria-checked="true"]').inner_text() == "修改时间"
    # 再点一下按钮收起
    mac.click(SORT)
    gone(mac, ".menu")
    mac.click(SORT)
    menu_pick(mac, "名称")
    mac.wait_for_function(f"() => ({SHOWN})()[0] === '苯的硝化'")
    go(mac, "回收站")
    assert not mac.is_visible(SORT)


def test_searching_leaves_no_row_selected_and_sorts_by_time(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    mac.click(SORT)
    menu_pick(mac, "名称")
    mac.click(SEARCH)
    field = box(mac, f"{LIBRARY} header label")
    assert close_to(pixel(mac, field["x"] + 20, field["y"] - 2), (163, 206, 251), 8)  # 外面一圈淡蓝
    mac.keyboard.type("的")
    mac.wait_for_function(f"() => ({SHOWN})().join() === '导数的几何意义,苯的硝化'")
    assert mac.locator(f'{LIBRARY} nav [aria-current="page"]').count() == 0
    assert not mac.is_visible(SORT)
    # 清空以后回到原来那一栏，还按名称排
    mac.keyboard.press("Escape")
    mac.wait_for_function(f"() => ({SHOWN})().length === 6")
    assert mac.locator(f'{LIBRARY} nav [aria-current="page"]').inner_text().split() == ["全部白板", "6"]
    assert mac.is_visible(SORT)


# ------------------------------------------------------------------- 格子


def test_cards_have_the_measures_of_the_prototype(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    first, second = box(mac, f"{CARD} .board-card"), box(mac, f"{CARD}:nth-child(2) .board-card")
    assert first["x"] == 240 and first["y"] == 74
    assert abs(first["width"] / first["height"] - 4 / 3) < 0.01
    assert abs(second["x"] - right(first) - 20) < 0.6
    assert 176 <= first["width"] < 200
    # 名字和时间左边对齐，都是常规体；时间小一号
    name, when = mac.locator(f"{CARD} .board-name").first, mac.locator(f"{CARD} .board-date").first
    text = "(n) => { const r = document.createRange(); r.selectNodeContents(n); return r.getBoundingClientRect().x; }"
    assert abs(name.evaluate(text) - when.evaluate(text)) <= 1
    assert when.evaluate("(n) => getComputedStyle(n).fontSize") == "11px"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_selected_card_has_a_ring_and_a_blue_name(browser, make_server, theme):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板", theme=theme)
    mac.click(card("匀变速直线运动"))
    mac.mouse.move(700, 700)
    mac.wait_for_function(QUIET)
    thumb = box(mac, f"{card('匀变速直线运动')} .board-card")
    name = box(mac, f"{card('匀变速直线运动')} .board-name")
    window = (255, 255, 255) if theme == "light" else (29, 29, 31)
    # 缩略图、一道窗口底色的缝、一圈强调色
    assert close_to(pixel(mac, thumb["x"] - 1, middle(thumb)), window)
    assert close_to(pixel(mac, thumb["x"] - 3, middle(thumb)), ACCENT[theme])
    assert close_to(pixel(mac, name["x"] + 3, middle(name)), ACCENT[theme])
    # 蓝底只到名字那么宽，不是一整条
    assert name["width"] < thumb["width"]
    # 点空白处取消，名字也变回来
    mac.mouse.click(700, 700)
    mac.wait_for_function(QUIET)
    assert close_to(pixel(mac, name["x"] + 3, middle(name)), window)


@pytest.mark.webkit
def test_a_card_can_be_reached_and_opened_from_the_keyboard(browser, make_server):
    server = make_server(prepare=seeded())
    mac = library(browser, server, nav="全部白板")
    mac.focus(SEARCH)
    target = mac.locator(card("匀变速直线运动"))
    for _ in range(6):
        mac.keyboard.press("Tab")
        if target.evaluate("(n) => n === document.activeElement"):
            break
    assert target.evaluate("(n) => n === document.activeElement && n.matches(':focus-visible')")
    # 别的设备改了名字，这边重画，焦点还在这一块上
    mac.evaluate(
        "() => whiteboard.net.send({ t: 'rename', board: whiteboard.ui.boards.find(b => b.name === '苯的硝化').id, name: '苯' })"
    )
    mac.wait_for_function(f"() => ({SHOWN})().includes('苯')")
    assert target.evaluate("(n) => n === document.activeElement")
    mac.keyboard.press("Enter")
    gone(mac, ".gallery")
    mac.wait_for_function("() => document.querySelector('#topbar').innerText.includes('匀变速直线运动')")


def test_return_presses_the_button_that_has_the_focus(browser, make_server):
    """用 Tab 走到边栏的设置上按回车是进设置，不是打开选中的那块白板。"""
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    mac.click(card("力学笔记"))
    mac.focus(row("设置"))
    mac.keyboard.press("Enter")
    mac.wait_for_function(f"() => document.querySelector('{LIBRARY} header h1')?.textContent === '设置'")


# ------------------------------------------------------------------- 列表


@pytest.mark.webkit
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_list_has_four_columns_and_alternating_rows(browser, make_server, theme):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板", theme=theme)
    as_list(mac)
    heads = mac.locator(f'{LIBRARY} main [role="columnheader"]')
    assert heads.all_inner_texts() == ["名称", "修改时间", "文件夹", "种类"]
    third = mac.locator(card("导数的几何意义"))
    assert third.inner_text().split("\n") == ["导数的几何意义", "昨天 12:00", "数学", "笔记"]
    # 每列和表头对齐
    for index in range(1, 4):
        cell = third.locator(":scope > *").nth(index).bounding_box()
        assert abs(cell["x"] - heads.nth(index).bounding_box()["x"]) < 1
    rows = [box(mac, card(name)) for name, *_ in BOARDS]
    assert [r["height"] for r in rows] == [30] * 6 and rows[1]["y"] - rows[0]["y"] == 30
    # 隔一行一道淡灰；选中的整行是强调色，字是白的
    mac.mouse.move(700, 700)
    window = (255, 255, 255) if theme == "light" else (29, 29, 31)
    assert pixel(mac, rows[1]["x"] + 300, middle(rows[1])) == window
    assert pixel(mac, rows[4]["x"] + 300, middle(rows[4])) != window
    mac.click(card("导数的几何意义"))
    mac.mouse.move(700, 700)
    mac.wait_for_function(QUIET)
    assert close_to(pixel(mac, rows[2]["x"] + 300, middle(rows[2])), ACCENT[theme])
    assert third.evaluate("(n) => getComputedStyle(n).color") == "rgb(255, 255, 255)"


def test_the_trash_shows_when_a_board_was_deleted_in_the_list(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(trashed=("苯的硝化",))), nav="回收站")
    as_list(mac)
    assert mac.locator(f'{LIBRARY} main [role="columnheader"]').nth(1).inner_text() == "删除时间"


@pytest.mark.parametrize("nav", ["最近", "全部白板", "设置"])
def test_the_smallest_window_does_not_scroll_sideways(browser, make_server, nav):
    """窗口最窄是 800：列表的四列收窄，名字那一栏留得下。"""
    mac = library(browser, make_server(prepare=seeded()), nav=nav, size=(800, 560))
    fits = f"() => [...document.querySelectorAll('{LIBRARY}, {LIBRARY} *')].every((n) => {{ const s = getComputedStyle(n); return s.overflowX === 'hidden' || s.overflowX === 'clip' || n.scrollWidth <= n.clientWidth + 1 || s.display === 'inline'; }})"
    if nav != "设置":
        as_list(mac)
        assert box(mac, f'{LIBRARY} main [role="columnheader"]')["width"] >= 120
        assert right(box(mac, NEW)) <= 800
    assert mac.evaluate(fits)


# ------------------------------------------------------------------- 最近的分组


def at(year, month, day, hour=0, minute=0, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=ZoneInfo(ZONE))


EDGES = [
    ("今天零点", "", "note", at(2026, 12, 22)),
    ("昨天最后一秒", "", "note", at(2026, 12, 21, 23, 59, 59)),
    ("六天前零点", "", "note", at(2026, 12, 16)),
    ("六天前零点之前", "", "note", at(2026, 12, 15, 23, 59, 59)),
]


@pytest.mark.parametrize("view", ["grid", "list"])
def test_recent_boards_are_grouped_by_the_local_calendar_day(browser, make_server, view):
    """今天从零点起；本周是今天之前的六天，和今天凑满七天；再往前是更早。"""
    mac = library(browser, make_server(prepare=seeded(EDGES)))
    if view == "list":
        as_list(mac)
    assert mac.evaluate(GROUPS) == [
        ["今天", "今天零点"],
        ["本周", "昨天最后一秒", "六天前零点"],
        ["更早", "六天前零点之前"],
    ]
    titles = mac.locator(f"{LIBRARY} main :is(.lib-section-title, .lib-row-group)")
    assert titles.first.evaluate("(n) => getComputedStyle(n).fontSize") == "11px"


def test_the_groups_follow_the_time_zone_of_this_mac(browser, make_server):
    """同样的几块白板，在东京看：上海的零点是那边的一点，昨天最后一秒已经是今天。"""
    mac = library(browser, make_server(prepare=seeded(EDGES)), zone="Asia/Tokyo")
    assert mac.evaluate(GROUPS) == [
        ["今天", "今天零点", "昨天最后一秒"],
        ["本周", "六天前零点", "六天前零点之前"],
    ]


def test_the_groups_move_on_when_midnight_passes(browser, make_server):
    """白板库一直开着：过了零点，今天的变成本周，滚到哪还在哪，不用重新打开。"""
    boards = [(f"第 {n} 块", "", "note", at(2026, 12, 22, 9, n)) for n in range(30)]
    mac = library(browser, make_server(prepare=seeded(boards)), now=at(2026, 12, 22, 23, 58))
    assert [group[0] for group in mac.evaluate(GROUPS)] == ["今天"]
    scroller = f"{LIBRARY} main > :last-child"
    mac.locator(scroller).evaluate("(n) => { n.scrollTop = 200; }")
    mac.clock.fast_forward("00:01:00")
    assert [group[0] for group in mac.evaluate(GROUPS)] == ["今天"]
    mac.clock.fast_forward("00:01:10")
    mac.wait_for_function(f"() => ({GROUPS})()[0][0] === '本周'")
    assert mac.locator(f"{CARD} .board-date").first.inner_text() == "昨天 09:29"
    assert mac.locator(scroller).evaluate("(n) => n.scrollTop") == 200


def test_midnight_does_not_interrupt_a_name_being_typed(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(EDGES[:1])), now=at(2026, 12, 22, 23, 59))
    board_menu(mac)
    menu_pick(mac, "重命名")
    mac.wait_for_function("() => document.activeElement.matches('input.board-name')")
    mac.keyboard.type("半夜")
    mac.clock.fast_forward("00:02:00")
    mac.keyboard.type("改名")
    assert mac.evaluate("() => document.activeElement.value") == "半夜改名"
    mac.keyboard.press("Enter")
    mac.wait_for_function("() => whiteboard.ui.boards.some((b) => b.name === '半夜改名')")


# ------------------------------------------------------------------- 新建白板


@pytest.mark.webkit
def test_new_boards_come_from_a_popover_with_three_rows(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()))
    mac.click(NEW)
    mac.wait_for_function(QUIET)
    panel, button = box(mac, PANEL), box(mac, NEW)
    assert panel["width"] == 216
    assert panel["y"] == bottom(button) + 10 and right(panel) == right(button) + 4
    texts = [node.inner_text().split("\n") for node in mac.locator(f"{PANEL} button").all()]
    assert texts == [["白板", "四向延伸"], ["笔记", "向下延伸"], ["导入 PDF 或图片…", "导入为新白板"]]
    # 按钮保持按下的样子；再点一下收起
    assert close_to(pixel(mac, button["x"] + 3, button["y"] + 14), (227, 227, 228))
    mac.click(NEW)
    gone(mac, PANEL.replace(":not(.leaving)", ""))
    mac.click(NEW)
    mac.wait_for_selector(PANEL)
    mac.keyboard.press("Escape")
    gone(mac, PANEL.replace(":not(.leaving)", ""))
    assert mac.locator(LIBRARY).count() == 1


def test_the_popover_survives_a_change_from_another_device(browser, make_server):
    """面板开着时别的设备改了名字，白板库重画：面板还在，按钮还是按下的样子，再点一下收起。"""
    mac = library(browser, make_server(prepare=seeded()))
    mac.click(NEW)
    mac.wait_for_selector(PANEL)
    mac.evaluate("() => whiteboard.net.send({ t: 'rename', board: whiteboard.ui.boards[0].id, name: '改过的名字' })")
    mac.wait_for_function(f"() => ({SHOWN})().includes('改过的名字')")
    button = box(mac, NEW)
    assert mac.locator(PANEL).count() == 1
    assert close_to(pixel(mac, button["x"] + 3, button["y"] + 14), (227, 227, 228))
    mac.click(NEW)
    gone(mac, PANEL.replace(":not(.leaving)", ""))


@pytest.mark.parametrize("label,kind", [("四向延伸", "board"), ("向下延伸", "note")])
def test_picking_a_kind_makes_that_board_in_the_open_folder(browser, make_server, label, kind):
    mac = library(browser, make_server(prepare=seeded()), nav="数学")
    mac.click(NEW)
    mac.click(f'{PANEL} button:has-text("{label}")')
    mac.wait_for_function("() => whiteboard.ui.boards.length === 7")
    gone(mac, ".gallery")
    mac.wait_for_function("(kind) => whiteboard.state.kind === kind && !whiteboard.state.strokes.length", arg=kind)
    open_gallery(mac)
    assert mac.locator(f"{LIBRARY} header h1").inner_text() == "数学"
    assert mac.locator(CARD).count() == 3


def test_the_import_row_opens_the_file_picker(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()))
    mac.click(NEW)
    with mac.expect_file_chooser() as chooser:
        mac.click(f'{PANEL} button:has-text("导入为新白板")')
    assert chooser.value.is_multiple()


# ------------------------------------------------------------------- 菜单


def menu_rows(page):
    return page.locator(f"{MENU} > *:not([role=separator])").all_inner_texts()


def test_the_menu_of_a_board_lists_the_folders(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    mac.click(card("匀变速直线运动"), button="right")
    assert menu_rows(mac) == [
        "打开", "重命名", "复制", "导出…", "移到文件夹", "数学", "物理", "不放在文件夹中", "新建文件夹", "移到回收站",
    ]  # fmt: skip
    assert mac.locator(f'{MENU} [aria-checked="true"]').all_inner_texts() == ["物理"]
    # 小标题只是字，不能点
    caption = mac.locator(f'{MENU} > :text-is("移到文件夹")')
    assert caption.evaluate("(n) => n.tagName !== 'BUTTON' && getComputedStyle(n).fontSize") == "11px"
    assert style(mac, f'{MENU} button:has-text("移到回收站")', "color") == "rgb(224, 53, 43)"
    mac.click(f'{MENU} button:has-text("数学")')
    mac.wait_for_function("() => whiteboard.ui.boards.find((b) => b.name === '匀变速直线运动').folder === '数学'")
    mac.wait_for_function(f"() => document.querySelector('{folder_row('数学')} .lib-nav-count').textContent === '3'")


@pytest.mark.webkit
def test_the_menu_of_several_boards_moves_or_trashes_them_all(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    mac.click(card("力学笔记"))
    mac.click(card("匀变速直线运动"), modifiers=["ControlOrMeta"])
    mac.click(card("匀变速直线运动"), button="right")
    assert menu_rows(mac) == ["移到文件夹", "数学", "物理", "不放在文件夹中", "新建文件夹", "移到回收站"]
    mac.click(f'{MENU} button:has-text("不放在文件夹中")')
    mac.wait_for_function("() => !whiteboard.ui.boards.some((b) => b.folder === '物理')")


def test_many_folders_go_into_a_submenu(browser, make_server):
    """文件夹多的时候不把菜单撑到窗口外面：收进移到文件夹的子菜单，子菜单放不下就在里面滚。"""
    names = tuple(f"第{n:02d}章" for n in range(1, 41))
    mac = library(browser, make_server(prepare=seeded(BOARDS[:1], folders=("物理", *names))), size=(800, 560))
    mac.click(card("力学笔记"), button="right")
    assert "第01章" not in menu_rows(mac)
    mac.click(f'{MENU} button:has-text("移到文件夹")')
    last = mac.locator('.menu button:has-text("第40章")')
    last.scroll_into_view_if_needed()
    for shape in (node.bounding_box() for node in mac.locator(".menu").all()):
        assert shape["y"] >= 0 and bottom(shape) <= 560
    last.click()
    mac.wait_for_function("() => whiteboard.ui.boards[0].folder === '第40章'")


# ------------------------------------------------------------------- 回收站、空的、确认框


def test_a_submenu_opened_at_once_sits_beside_its_row(browser, make_server):
    """右键菜单还在展开就指到「移到文件夹」：子菜单开在它展开完以后的那一行旁边。"""
    names = tuple(f"第{n:02d}章" for n in range(1, 13))
    mac = library(browser, make_server(prepare=seeded(BOARDS[:1], folders=names)))
    mac.add_style_tag(
        content=".menu { animation-duration: 1.5s !important; animation-timing-function: linear !important; }"
    )
    board_menu(mac)
    row = mac.locator(f'{MENU} button:has-text("移到文件夹")')
    box = row.bounding_box()
    mac.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    child = mac.locator('.menu[data-depth="1"]')
    child.wait_for()
    assert mac.evaluate("() => document.getAnimations().some((a) => a.animationName === 'menu-in')"), (
        "菜单已经展开完了，没有测到"
    )
    still(mac)
    row, child = row.bounding_box(), child.bounding_box()
    assert abs(child["x"] - (row["x"] + row["width"] - 4)) < 0.6
    assert abs(child["y"] - (row["y"] - 5)) < 0.6


def test_the_trash_has_its_note_and_button_above_the_boards(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(trashed=("苯的硝化",))), nav="回收站")
    empty = f'{LIBRARY} main button:has-text("清空回收站")'
    note = mac.locator(f'{LIBRARY} main :text-is("白板会在 30 天后永久删除")').first.bounding_box()
    button = box(mac, empty)
    assert abs(middle(note) - middle(button)) <= 6 and button["height"] == 22
    assert button["y"] > 52 and right(button) == 1260
    assert not mac.is_visible(NEW)
    mac.click(empty)
    mac.wait_for_function(QUIET)
    dialog = box(mac, '.dialog:has-text("清空回收站")')
    assert dialog["width"] == 260 and abs(dialog["x"] + 130 - 640) <= 1
    assert mac.locator(".dialog svg").count() == 0
    cancel, yes = box(mac, '.dialog button:has-text("取消")'), box(mac, '.dialog button:text-is("清空")')
    assert cancel["width"] == yes["width"] == 110 and cancel["height"] == yes["height"] == 28
    mac.click('.dialog button:text-is("清空")')
    mac.wait_for_selector(f'{LIBRARY} main :text-is("回收站为空")')
    # 空了以后这一条和按钮都没有了
    assert mac.locator(empty).count() == 0
    assert mac.locator(f'{LIBRARY} main :text-is("白板会在 30 天后永久删除")').count() == 0


def test_an_empty_folder_says_so_in_the_middle(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(folders=("物理", "数学", "化学"))), nav="化学")
    text = box(mac, f'{LIBRARY} main :text-is("文件夹为空")')
    button = f'{LIBRARY} main .gallery-empty button:has-text("新建白板")'
    shape = box(mac, button)
    assert abs(text["x"] + text["width"] / 2 - 750) <= 2 and 270 <= text["y"] <= 330
    assert shape["height"] == 28 and close_to(pixel(mac, shape["x"] + 8, middle(shape)), (255, 255, 255), 1)
    mac.click(button)
    mac.click(f'{PANEL} button:has-text("向下延伸")')
    mac.wait_for_function("() => whiteboard.ui.boards.some((b) => b.folder === '化学')")


# ------------------------------------------------------------------- 设置、深色


def test_the_settings_page_uses_the_cards_of_the_panels(browser, make_server):
    mac = open_at(browser, make_server(prepare=seeded()))
    mac.evaluate(
        "() => { const ui = whiteboard.ui; ui.native = true; ui.info = { native: true, urls: ['http://192.168.1.20:8787/'],"
        " data_dir: '/Users/me/Library/Application Support/Whiteboard', remote_permissions: { manage: true }, apps: [] }; }"
    )
    open_gallery(mac)
    go(mac, "设置")
    # 打开白板库时这台 Mac 报一次「没在看白板」，服务端回一份设备名单，这一页跟着重画：重画完再量
    mac.wait_for_function(
        "() => { const me = whiteboard.devices.find((d) => d.id === whiteboard.net.clientId);"
        " return whiteboard.viewSent === '[null,null]' && me.label !== 'Mac' && !me.view; }"
    )
    page = f"{LIBRARY} main"
    group = box(mac, f'{page} [role="switch"] >> xpath=ancestor::*[contains(@class,"perm-list")]')
    assert group["width"] == 468 and abs(group["x"] + 234 - 750) <= 1 and group["height"] == 144
    switch = box(mac, f'{page} [role="switch"]')
    assert (switch["width"], switch["height"]) == (32, 19)
    # 已配对设备和权限一样宽，二维码从「添加设备…」打开
    devices = box(mac, f"{page} .pair-list")
    assert devices["width"] == group["width"] and devices["x"] == group["x"]
    assert mac.locator(f'{page} .pair-list button:has-text("添加设备…")').count() == 1
    # 按钮是白底的普通按钮
    shape = box(mac, f'{page} button:has-text("更改…")')
    assert shape["height"] == 22 and close_to(pixel(mac, shape["x"] + 4, middle(shape)), (255, 255, 255), 1)
    assert style(mac, f'{page} h2:has-text("存储位置")', "fontSize") == "11px"


def test_the_dark_library_uses_the_window_colours(browser, make_server):
    mac = library(browser, make_server(prepare=seeded()), theme="dark")
    assert close_to(pixel(mac, 6, 400), (35, 35, 37), 1)
    assert close_to(pixel(mac, 700, 6), (41, 41, 44), 1)
    assert close_to(pixel(mac, 1270, 700), (29, 29, 31), 1)
    # 拖着文件经过时盖的那一层也是深的，字看得清
    mac.evaluate(
        "() => { const d = new DataTransfer(); d.items.add(new File([new Uint8Array(3)], 'a.png', { type: 'image/png' }));"
        f" document.querySelector('{LIBRARY} main').dispatchEvent(new DragEvent('dragover', {{ dataTransfer: d, bubbles: true, cancelable: true }})); }}"
    )
    mac.wait_for_selector('.drop-zone:has-text("导入为新白板")')
    mac.wait_for_function(QUIET)
    assert max(pixel(mac, 1200, 700)) < 80


def test_other_devices_keep_their_own_library(browser, make_server):
    """触摸设备上还是原来的样子：右上角是蓝色按钮，新建面板比 Mac 的大一号，返回在标题上面。"""
    context = browser.new_context(viewport={"width": 1180, "height": 820}, has_touch=True)
    tablet = prepare(context.new_page())
    tablet.goto(f"http://127.0.0.1:{make_server(prepare=seeded()).port}/?role=ipad")
    wait_online(tablet)
    open_gallery(tablet)
    tablet.tap(".lib-new")
    tablet.wait_for_function(QUIET)
    assert box(tablet, PANEL)["width"] == 280
    assert tablet.locator(f"{LIBRARY} main header .lib-back").count() == 1
    assert style(tablet, ".lib-new", "backgroundColor") == "rgb(0, 122, 255)"
