"""Mac 的导出对话框（docs/backlog/025-mac-ui-excalidraw.md 第四步）：左边页面列表，右边选项。

照 2026-12-21 的原型：700 × 476，左栏 212，选中的页外面一圈强调色，选项的名字靠右对齐。这里量原型里能量
出来的数，再查原型没画、应用原有的几样放在哪、还好不好用（当前页、PNG 也选纸张、像素尺寸）。
导出的内容、调整页框、整张长图、白板文件在 test_export_dialog.py 和 test_export_dialog_v2.py。
"""

from __future__ import annotations

import pytest

from e2e.more import more_pick
from e2e.screen import shot
from e2e.support import draw, gone, open_mac, open_touch, prepare, wait_online, wait_strokes
from e2e.test_doc_pages import drop_pdf
from e2e.test_export_dialog import CARDS, open_dialog, scribble, zoomed_out

QUIET = "() => document.getAnimations().every((a) => a.playState !== 'running')"
DIALOG = ".export-dialog"
FIELD = f'{DIALOG} input[aria-label="页码"]'
PAPER = f'{DIALOG} button[aria-label^="纸张"]'
PRIMARY = ".export-footer .primary"
UNDER = "([x, y, sel]) => !!document.elementFromPoint(x, y).closest(sel)"


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def middle_y(shape):
    return shape["y"] + shape["height"] / 2


def pixel(page, x, y):
    x, y = round(x), round(y)
    return shot(page, (x, y, x + 1, y + 1)).getpixel((0, 0))


def pick(page, label):
    page.click(f'.export-seg button:has-text("{label}")')


def radio(page, label):
    return page.locator(f'.export-radio:has-text("{label}") input[type="radio"]')


def labels(page):
    return [node.inner_text() for node in page.locator(".export-label").all() if node.is_visible()]


def selected(page):
    return page.evaluate(
        f"() => [...document.querySelectorAll('{CARDS}')]"
        ".flatMap((c, i) => c.getAttribute('aria-pressed') === 'true' ? [i + 1] : [])"
    )


def notes(browser, server, theme="light", name="期中复习提纲"):
    """一块起了名字的白板，竖着四组字，自动分成四页；导出对话框开着。"""
    context = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme=theme)
    mac = prepare(context.new_page())
    mac.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(mac)
    zoomed_out(mac, 8)
    for index in range(4):
        scribble(mac, 420, 110 + index * 170)
    wait_strokes(mac, 12)
    if name:
        mac.evaluate("(n) => whiteboard.net.send({ t: 'rename', board: whiteboard.state.id, name: n })", name)
        mac.wait_for_function("(n) => document.querySelector('#topbar').innerText.includes(n)", arg=name[:10])
    return mac


def dialog_open(browser, server, **kwargs):
    mac = notes(browser, server, **kwargs)
    open_dialog(mac, 4)
    mac.wait_for_function(QUIET)
    return mac


# ------------------------------------------------------------------- 样子


@pytest.mark.webkit
def test_the_dialog_has_the_size_and_columns_of_the_prototype(browser, server):
    mac = dialog_open(browser, server)
    d = box(mac, DIALOG)
    assert (d["width"], d["height"]) == (700, 476)
    assert (d["x"], d["y"]) == (290, 162)
    assert box(mac, ".export-side")["width"] == 212
    assert mac.locator(".export-title").inner_text().split() == ["导出", "期中复习提纲"]
    # 名字和「导出」是同一行标题，一样的字
    look = "(n) => { const s = getComputedStyle(n); return [s.color, s.fontWeight, s.fontSize]; }"
    first, second = mac.locator(".export-title span").all()
    assert first.evaluate(look) == second.evaluate(look)
    # 按钮条 56 高，按钮 28 高、右边留 20
    foot, go, cancel = box(mac, ".export-footer"), box(mac, PRIMARY), box(mac, '.export-footer button:has-text("取消")')
    assert foot["height"] == 56 and go["height"] == cancel["height"] == 28 and cancel["width"] == 68
    assert abs(d["x"] + d["width"] - 20 - (go["x"] + go["width"])) < 1
    assert abs(middle_y(go) - middle_y(foot)) <= 1


@pytest.mark.parametrize(
    "theme,raised,side", [("light", (255, 255, 255), (240, 240, 242)), ("dark", (47, 47, 50), (35, 35, 37))]
)
def test_the_dialog_uses_the_same_surfaces_as_the_panels(browser, server, theme, raised, side):
    mac = dialog_open(browser, server, theme=theme)
    d = box(mac, DIALOG)
    assert pixel(mac, d["x"] + 350, d["y"] + 400) == raised
    assert pixel(mac, d["x"] + 6, d["y"] + 200) == side


def test_the_options_come_in_the_order_of_the_prototype(browser, server):
    """「清晰度」排在最后；原型里 PNG 没有「纸张」，但它决定一页有多大，留着。"""
    mac = dialog_open(browser, server)
    assert labels(mac) == ["格式", "版式", "页面", "纸张", "分页"]
    pick(mac, "PNG")
    assert labels(mac) == ["格式", "版式", "页面", "纸张", "分页", "清晰度"]
    # 像素尺寸跟在清晰度后面，同一行
    hint, quality = box(mac, ".export-hint"), box(mac, '.export-seg[aria-label="清晰度"]')
    assert "像素" in mac.locator(".export-hint").inner_text()
    assert hint["x"] > quality["x"] + quality["width"] and abs(middle_y(hint) - middle_y(quality)) < 1
    # 六行都在，不用滚动
    assert mac.locator(".export-main").evaluate("(n) => n.scrollHeight <= n.clientHeight")
    pick(mac, "整张长图")
    assert labels(mac) == ["格式", "版式", "清晰度"]
    pick(mac, "WBZ")
    assert labels(mac) == ["格式"]


def test_labels_line_up_with_their_controls_and_nothing_jumps(browser, server):
    mac = dialog_open(browser, server)
    pick(mac, "PNG")
    rows = {
        "格式": '.export-seg[aria-label="格式"]',
        "版式": '.export-seg[aria-label="版式"]',
        "页面": ".export-range .export-radio",
        "纸张": PAPER,
        "分页": ".export-paging",
        "清晰度": '.export-seg[aria-label="清晰度"]',
    }
    rights = set()
    for name, control in rows.items():
        label = mac.locator(f'.export-label:text-is("{name}")')
        text = label.evaluate(
            "(n) => { const r = document.createRange(); r.selectNodeContents(n); const b = r.getBoundingClientRect();"
            " return { x: b.x, y: b.y, width: b.width, height: b.height }; }"
        )
        c = box(mac, control)
        assert abs(middle_y(text) - middle_y(c)) <= 1, (name, text, c)
        rights.add(text["x"] + text["width"])
        assert abs(c["x"] - (text["x"] + text["width"]) - 14) <= 1, (name, text, c)
    # 名字靠右对齐。不先取整再比：同一条线刚好在半个像素上时会取成两个数
    assert max(rights) - min(rights) < 1, rights
    # 换格式时，正点着的那排按钮不动
    before = box(mac, rows["格式"])
    pick(mac, "PDF")
    assert box(mac, rows["格式"]) == before
    pick(mac, "WBZ")
    assert box(mac, rows["格式"]) == before


def test_a_selected_page_has_a_ring_and_an_unselected_one_stays_readable(browser, server):
    mac = dialog_open(browser, server)
    assert mac.locator(".export-count").inner_text() == "已选 4 / 4 页"
    side = box(mac, ".export-side")
    thumb = box(mac, f"{CARDS} .export-thumb")
    assert abs(thumb["x"] - side["x"] - 14) < 1 and abs(thumb["width"] - 183) <= 1
    ring = (thumb["x"] - 3, thumb["y"] + thumb["height"] / 2)
    gap = (thumb["x"] - 1, ring[1])
    assert pixel(mac, *ring) == (0, 122, 255)
    assert pixel(mac, *gap) == (240, 240, 242)
    # 指上去蓝边还在
    mac.locator(CARDS).first.hover()
    mac.wait_for_function(QUIET)
    assert pixel(mac, *ring) == (0, 122, 255)
    # 页码在左下角，18 高
    pill = box(mac, f"{CARDS} .export-check")
    assert abs(pill["x"] - thumb["x"] - 6) < 1 and pill["height"] == 18
    assert abs(thumb["y"] + thumb["height"] - 6 - (pill["y"] + pill["height"])) < 1

    mac.locator(CARDS).first.click()
    mac.mouse.move(640, 30)
    mac.wait_for_function(QUIET)
    assert mac.locator(".export-count").inner_text() == "已选 3 / 4 页"
    assert pixel(mac, *ring) == (240, 240, 242)
    # 没选中的纸不变淡（靠上的留白处取一点）
    assert pixel(mac, thumb["x"] + thumb["width"] / 2, thumb["y"] + 3) == (255, 255, 255)


def test_a_long_name_stays_on_one_line(browser, server):
    mac = dialog_open(browser, server, name="一份名字特别特别长的白板" * 6)
    title, main = box(mac, ".export-title"), box(mac, ".export-main")
    assert title["height"] < 45
    name = box(mac, ".export-board-name")
    assert name["x"] + name["width"] <= main["x"] + main["width"] - 23


def test_a_small_window_keeps_every_option_reachable(browser, server):
    mac = dialog_open(browser, server)
    mac.set_viewport_size({"width": 800, "height": 420})
    pick(mac, "PNG")
    d = box(mac, DIALOG)
    assert d["y"] >= 19 and d["y"] + d["height"] <= 401
    best = mac.locator('.export-seg button:has-text("最高")')
    best.scroll_into_view_if_needed()
    b, foot = best.bounding_box(), box(mac, ".export-footer")
    assert b["y"] + b["height"] <= foot["y"]
    best.click()
    assert best.get_attribute("aria-checked") == "true"


# ------------------------------------------------------------------- 选页


def test_the_current_page_is_one_of_the_page_choices(browser, server):
    """原型左栏只有「全选」；「当前页」挪到右边，和全部、页码、所选的页排在一起。"""
    mac = notes(browser, server)
    # 把第三组字移到窗口正中
    mac.evaluate(
        "() => { const p = whiteboard.state.strokes[6].p;"
        " whiteboard.viewport.centerOn(p[0], p[1], whiteboard.renderer.viewW, whiteboard.renderer.viewH);"
        " whiteboard.renderer.requestFull(); }"
    )
    open_dialog(mac, 4)
    names = [n.strip() for n in mac.locator(".export-radio").all_inner_texts()]
    assert names == ["全部 4 页", "当前页", "页码", "所选的页"]
    radio(mac, "当前页").check()
    assert selected(mac) == [3]
    assert mac.locator(".export-count").inner_text() == "已选 1 / 4 页"
    # 点列表里的一页，就变成自己选的
    mac.locator(CARDS).first.click()
    assert radio(mac, "所选的").is_checked()
    assert selected(mac) == [1, 3]
    # 换了纸张，页重新分过，选的还是正在看的那一页
    radio(mac, "当前页").check()
    mac.click(PAPER)
    mac.click('.menu-item:has-text("A4")')
    mac.wait_for_function(
        f"() => {{ const r = document.querySelector('{CARDS} .export-thumb').getBoundingClientRect();"
        " return Math.abs(r.height / r.width - 841.89 / 595.28) < 0.02; }"
    )
    assert radio(mac, "当前页").is_checked()
    assert selected(mac) == [3]


@pytest.mark.webkit
def test_clicking_the_page_field_switches_to_it_and_typing_replaces(browser, server):
    """点一下页码框就换到「页码」；框里先写着现在选的页，直接打字就换掉。"""
    mac = dialog_open(browser, server)
    mac.click(FIELD)
    assert radio(mac, "页码").is_checked()
    assert mac.locator(FIELD).input_value() == "1-4"
    mac.keyboard.type("2-3")
    assert mac.locator(FIELD).input_value() == "2-3"
    assert selected(mac) == [2, 3]
    # 已经在打字了，再点一下只是挪光标
    mac.click(FIELD, position={"x": 110, "y": 10})
    mac.keyboard.type(", 4")
    assert selected(mac) == [2, 3, 4]


# ------------------------------------------------------------------- 纸张菜单、层级、键盘


@pytest.mark.webkit
def test_the_paper_menu_opens_above_the_dialog(browser, server):
    mac = dialog_open(browser, server)
    assert mac.locator(PAPER).inner_text().strip() == "跟随内容"
    mac.click(PAPER)
    menu = mac.wait_for_selector('.menu[aria-label="纸张"]')
    mac.wait_for_function(QUIET)
    items = mac.locator(".menu .menu-item")
    assert items.all_inner_texts() == ["跟随内容", "A4", "A3", "Letter"]
    assert [i.get_attribute("aria-checked") for i in items.all()] == ["true", "false", "false", "false"]
    m, b = menu.bounding_box(), box(mac, PAPER)
    assert abs(m["x"] - b["x"]) < 1 and abs(m["y"] - (b["y"] + b["height"] + 6)) < 1
    assert mac.evaluate(UNDER, [m["x"] + 40, middle_y(m), ".menu"])
    # Esc 先收菜单，对话框还在；再按一次才关对话框
    mac.keyboard.press("Escape")
    gone(mac, ".menu")
    assert mac.locator(f"{DIALOG}:not(.leaving)").is_visible()
    # 再点一次按钮就收起
    mac.click(PAPER)
    mac.wait_for_selector(".menu")
    mac.click(PAPER)
    gone(mac, ".menu")
    mac.click(PAPER)
    with mac.expect_response(lambda r: "/pages?paper=letter" in r.url):
        mac.click('.menu-item:has-text("Letter")')
    assert mac.locator(PAPER).inner_text().strip() == "Letter"
    mac.keyboard.press("Escape")
    gone(mac, DIALOG)


def test_the_dialog_covers_the_options_strip_and_an_open_panel(browser, server):
    mac = notes(browser, server)
    strip = box(mac, "#props")
    mac.click('#topbar button[aria-label="白板设置"]')
    mac.wait_for_selector(".panel-settings")
    mac.wait_for_function(QUIET)
    panel = box(mac, ".panel-settings")
    # 面板开着时从别处开导出（点顶栏上的按钮会先收起面板）
    mac.evaluate("() => whiteboard.openExport()")
    mac.wait_for_selector(CARDS)
    for shape in (strip, panel):
        assert mac.evaluate(UNDER, [shape["x"] + 30, middle_y(shape), ".export-scrim"]), shape
    # 对话框自己和面板重叠的地方，看到的是对话框
    mac.click(PAPER)
    m = mac.wait_for_selector(".menu").bounding_box()
    assert mac.evaluate(UNDER, [m["x"] + 40, middle_y(m), ".menu"])


@pytest.mark.webkit
def test_shortcuts_do_not_reach_the_board_behind_the_dialog(browser, server):
    """对话框开着时按 E、⌘Z：不切工具，也不撤销后面白板上的笔迹。"""
    mac = notes(browser, server)
    pen = mac.locator('#toolbar button[aria-label="钢笔"]')
    assert pen.get_attribute("aria-checked") == "true"
    open_dialog(mac, 4)
    pick(mac, "PNG")
    mac.keyboard.press("e")
    mac.keyboard.press("ControlOrMeta+z")
    mac.click('.export-footer button:has-text("取消")')
    gone(mac, DIALOG)
    assert pen.get_attribute("aria-checked") == "true"
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 12
    # 关了之后快捷键照常
    mac.keyboard.press("ControlOrMeta+z")
    wait_strokes(mac, 11)


def test_adjusting_the_pages_leaves_the_title_bar_as_it_is(browser, server):
    """调整页框时页框以外蒙一层白；深色外观下这一层以前把顶栏也蒙成了灰白色。"""
    mac = notes(browser, server, theme="dark")
    title = box(mac, "#topbar")
    spot = (title["width"] * 0.3, title["height"] / 2)
    bar = pixel(mac, *spot)
    board = pixel(mac, 40, 700)
    open_dialog(mac, 4)
    mac.click('.export-paging button:has-text("调整")')
    mac.wait_for_selector(".export-frame")
    assert pixel(mac, *spot) == bar
    assert pixel(mac, 40, 700) != board  # 白板上照样蒙着


# ------------------------------------------------------------------- 别的对话框和设备


def test_the_import_dialog_looks_the_same(browser, server):
    """导入 PDF 的对话框和导出是同一套：同样大小，两列缩略图放得进左栏。"""
    mac = open_mac(browser, server.port)
    drop_pdf(mac, "讲义.pdf", 5)
    mac.wait_for_selector(".import-dialog")
    mac.wait_for_function(QUIET)
    d, side = box(mac, ".import-dialog"), box(mac, ".export-side")
    assert (d["width"], d["height"], side["width"]) == (700, 476, 212)
    assert mac.locator(".export-count").inner_text() == "已选 5 / 5 页"
    thumbs = [node.bounding_box() for node in mac.locator(".export-thumb").all()]
    assert thumbs[0]["y"] == thumbs[1]["y"] and thumbs[0]["width"] == thumbs[1]["width"]
    assert thumbs[1]["x"] + thumbs[1]["width"] <= side["x"] + side["width"] - 13
    assert abs(thumbs[0]["height"] / thumbs[0]["width"] - 842 / 595) < 0.02


def test_shortcuts_do_not_reach_the_board_behind_the_import_dialog(browser, server):
    mac = notes(browser, server)
    pen = mac.locator('#toolbar button[aria-label="钢笔"]')
    drop_pdf(mac, "讲义.pdf", 2)
    mac.wait_for_selector(".import-dialog .export-card")
    mac.locator(".import-dialog .export-card").first.click()
    mac.keyboard.press("e")
    mac.keyboard.press("ControlOrMeta+z")
    mac.keyboard.press("Escape")
    gone(mac, ".import-dialog")
    assert pen.get_attribute("aria-checked") == "true"
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 12


def test_touch_devices_keep_their_export_dialog(browser, server):
    touch = open_touch(browser, server.port)
    draw(touch, [(300, 300), (360, 320), (420, 300)])
    wait_strokes(touch, 1)
    more_pick(touch, "导出…")
    touch.wait_for_selector(CARDS)
    touch.wait_for_function(QUIET)
    d = box(touch, DIALOG)
    assert (d["width"], d["height"]) == (760, 540)
    assert box(touch, ".export-side")["width"] == 236
    assert labels(touch) == ["格式", "范围", "页面", "纸张", "分页"]
    assert touch.locator(".export-count").inner_text() == "已选 1 页"
    # 纸张还是系统的下拉框，当前页还是左栏上的链接
    with touch.expect_response(lambda r: "/pages?paper=a4" in r.url):
        touch.select_option(".export-popup select", "a4")
    assert touch.locator(".export-popup > span").first.inner_text() == "A4"
    touch.tap('.text-btn:has-text("取消全选")')
    assert touch.locator(".export-count").inner_text() == "已选 0 页"
    touch.tap('.text-btn:has-text("当前页")')
    assert touch.locator(".export-count").inner_text() == "已选 1 页"
