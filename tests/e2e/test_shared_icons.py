"""iPad 和 Mac 上同一样东西长得一样（docs/backlog/042-shared-icons.md 的第 1、2、5 步）。

新建白板三行的名字、先后、图标相同，只有大小不同；白板的卡片上只有名字和时间，种类交给读屏；
两边都有的图标是同一个图形。
"""

from __future__ import annotations

import re
from functools import partial

import pytest

from e2e.support import LIBRARY, menu_pick, open_gallery, open_mac, open_touch

pytestmark = pytest.mark.webkit

NEW = f'{LIBRARY} header button[aria-label="新建白板"]'
PANEL = '[role="dialog"][aria-label="新建白板"]:not(.leaving)'
CARD = f"{LIBRARY} main [data-board]"
QUIET = "() => document.getAnimations().every((a) => a.playState !== 'running')"
ROWS = [["白板", "四向延伸"], ["笔记", "向下延伸"], ["导入 PDF 或图片…", "导入为新白板"]]
OPENERS = {"mac": open_mac, "ipad": partial(open_touch, picker=True)}


def new_board_panel(page):
    """白板库里点「新建白板」，等弹出来的面板停下。"""
    open_gallery(page)
    page.click(NEW)
    page.wait_for_selector(PANEL)
    page.wait_for_function(QUIET)
    return page.locator(f"{PANEL} button")


def drawing(node):
    """里面（第一个）图标画的线：每个图形的标签和坐标，不管它多大、多粗、什么颜色。"""
    return node.locator("svg").first.evaluate(
        "(svg) => [...svg.querySelectorAll('path, rect, circle')].map((n) => [n.tagName, ...[...n.attributes].map((a) => a.name + '=' + a.value)].join(' '))"
    )


def test_new_board_offers_the_same_three_rows_on_both(browser, server):
    """名字、小字、先后和图标都一样；iPad 一行 64，Mac 一行 46。图标的大小写在图标自己身上，旧的 iPad 上才不会撑大。"""
    pictures = {}
    for role, height, size in (("mac", 46, 24), ("ipad", 64, 30)):
        rows = new_board_panel(OPENERS[role](browser, server.port))
        assert [text.split("\n") for text in rows.all_inner_texts()] == ROWS, role
        for row in rows.all():
            assert row.bounding_box()["height"] == height
            icon = row.locator("svg")
            assert (icon.get_attribute("width"), icon.get_attribute("height")) == (str(size), str(size))
            shape = icon.bounding_box()
            assert (round(shape["width"]), round(shape["height"])) == (size, size)
        pictures[role] = [drawing(row) for row in rows.all()]
    assert pictures["mac"] == pictures["ipad"]
    first, second, third = pictures["mac"]
    assert first and second and third and first != second != third != first


@pytest.mark.parametrize("role", list(OPENERS))
@pytest.mark.parametrize("name", ["白板", "笔记"])
def test_the_row_makes_the_kind_it_names(browser, server, role, name):
    """点「笔记」建出来的是向下延伸的，点「白板」是四向延伸的：Mac 列表的「种类」一列写着是哪一种。"""
    page = OPENERS[role](browser, server.port)
    rows = new_board_panel(page)
    rows.nth([text for text, _ in ROWS].index(name)).click()
    page.wait_for_selector(LIBRARY, state="detached")
    page.wait_for_function("(kind) => __t.board().kind === kind", arg={"白板": "board", "笔记": "note"}[name])

    mac = open_mac(browser, server.port)
    open_gallery(mac)
    mac.click(f'{LIBRARY} [data-nav="all"]')
    mac.click(f'{LIBRARY} header button[aria-label="以列表显示"]')
    table = f"{LIBRARY} main .lib-table"
    mac.wait_for_function(f"() => document.querySelectorAll('{table} [data-board]').length === 2")
    heads = mac.locator(f'{table} [role="columnheader"]').all_inner_texts()
    kind = heads.index("种类")
    first = mac.locator(f"{table} [data-board]").first
    assert first.locator('[role="gridcell"]').nth(kind).inner_text() == name


def test_the_import_row_opens_the_file_picker_on_the_ipad(browser, server):
    page = OPENERS["ipad"](browser, server.port)
    rows = new_board_panel(page)
    with page.expect_file_chooser() as chooser:
        rows.nth(2).tap()
    assert chooser.value.is_multiple()


@pytest.mark.parametrize("role", list(OPENERS))
def test_cards_show_the_time_and_keep_the_kind_for_voiceover(browser, server, role):
    """卡片下面看得见的只有名字和时间，没有图标；读屏照样读出它是笔记还是白板。"""
    page = OPENERS[role](browser, server.port)
    new_board_panel(page).filter(has_text="向下延伸").click()
    page.wait_for_selector(LIBRARY, state="detached")
    page.wait_for_function("() => __t.board().kind === 'note'")
    open_gallery(page)
    page.click(f'{LIBRARY} [data-nav="all"]')
    page.wait_for_function(f"() => document.querySelectorAll('{CARD}').length === 2")
    for card, kind in zip(page.locator(CARD).all(), ("笔记", "白板"), strict=True):
        assert card.locator("svg, img").count() == 0
        # 占着地方的字：读屏的那几个字只有一个点大
        shown = card.evaluate(
            """(card) => {
                const texts = [];
                const walk = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
                while (walk.nextNode()) {
                    const range = document.createRange();
                    range.selectNodeContents(walk.currentNode);
                    const box = walk.currentNode.parentElement.getBoundingClientRect();
                    if (range.getBoundingClientRect().width > 0 && box.width > 2) texts.push(walk.currentNode.textContent);
                }
                return texts;
            }"""
        )
        assert len(shown) == 2 and shown[0] == kind, shown
        assert re.fullmatch(r"(昨天 )?\d\d:\d\d", shown[1]), shown
        assert card.aria_snapshot().count(kind) == 2, "名字（没起名，就叫它的种类）和种类各读一次"


def test_the_same_thing_has_the_same_drawing_on_both(browser, server):
    """边栏、搜索框、显示方式里两边都有的图标：同一个图形，只是大小、粗细不同。"""
    seen = {}
    for role, opener in OPENERS.items():
        page = opener(browser, server.port)
        open_gallery(page)
        page.click(f'{LIBRARY} button[aria-label="新建文件夹"]')
        page.keyboard.press("Enter")
        page.wait_for_selector(f'{LIBRARY} [data-nav^="folder:"]')
        found = {}
        for key in ("recent", "all", "trash", "settings"):
            found[key] = drawing(page.locator(f'{LIBRARY} [data-nav="{key}"]'))
        found["folder"] = drawing(page.locator(f'{LIBRARY} [data-nav^="folder:"]').first)
        found["search"] = drawing(page.locator(f"{LIBRARY} header .search-box"))
        page.click(f'{LIBRARY} [data-nav="all"]')
        if role == "mac":
            found["list"] = drawing(page.locator(f'{LIBRARY} header button[aria-label="以列表显示"]'))
        else:
            view = page.locator(f"{LIBRARY} header .lib-view")
            view.click()
            menu_pick(page, "列表")
            page.wait_for_selector(f"{LIBRARY} main .lib-table")
            found["list"] = drawing(view)
        seen[role] = found
    assert seen["mac"] == seen["ipad"]
