"""界面在难的内容下还对不对：很长的名字、很多项、空的、出错的、正在载入的（检查什么见 ui_check.py）。

用户从来不会只有三块白板、名字四个字。这里的服务端里有几十个文件夹、几十块白板，名字有写满
64 个字的中文、没有空格的英文和表情；一个页面里连着摆几十个状态，不逐个重开。
"""

from __future__ import annotations

import base64
import time

import pytest

from e2e.more import close_more, more_pick, open_more
from e2e.support import (
    IPAD_UA,
    TABLET_UA,
    board_menu,
    draw,
    enable_pk_picker,
    finger_drag,
    finger_hold,
    finger_tap,
    gone,
    menu_pick,
    new_page,
    open_gallery,
    pencil_stroke,
    triple_tap_status,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import drop_pdf, pdf_base64
from e2e.test_ipad_away import make_app  # noqa: F401 —— 夹具
from e2e.test_pairing_ipad import open_app, paired, tell, upload_doc
from e2e.ui_check import MAC_SIZES, TOUCH_SIZES, Tour, mac_window, still
from whiteboard import app as mac_app
from whiteboard.store import BoardStore

ZH = "二〇二六年秋季学期高等数学期中复习提纲和历年真题错题整理以及每一章的重点公式推导过程和老师上课补充的例题第三次修订版本打印用"[
    :64
]
EN = "Supercalifragilisticexpialidocious_LectureNotes_2026_final_v3_OK"
EMOJI = "👩‍🏫📐🧮 期末冲刺 🎉🎉🎉"
FOLDER_ZH = "高等数学和线性代数和概率论与数理统计三门课的所有随堂笔记和作业"
FOLDER_EN = "Introduction_to_Thermodynamics_and_Statistical_Mechanics"
DAY = 86400
APPS = ["demo", "a-very-long-application-name-32c"]
PHONE_BOOK = [
    {"label": "张三丰的 iPad Pro 12.9 英寸 第六代 学校发的那一台", "page": 3},
    {"label": "MacBook-Pro-of-Christopher-Alexander-Montgomery", "role": "mac", "page": 1},
    {"label": "Windows 上的 Edge", "role": "browser"},
    *[{"label": f"教室里的第 {n} 台 iPad", "page": n} for n in range(1, 12)],
]
HIDE_SIDE = '.lib-side button[title="隐藏边栏"]'


def crowded(config):
    """几十个文件夹、几十块白板。当前白板的名字和文件夹都很长，回收站里也有东西，装着两个应用。"""
    store = BoardStore(config.data_dir)
    now = time.time()
    for name in APPS:
        home = config.data_dir / "apps" / name
        home.mkdir(parents=True)
        (home / "index.html").write_text("<!doctype html>", "utf-8")
    for name in [FOLDER_ZH, FOLDER_EN, EMOJI, "空文件夹", *[f"第 {n} 章" for n in range(1, 37)]]:
        store.create_folder(name)
    names = [EN, EMOJI, "", "x", *[f"第 {n} 讲" for n in range(1, 50)], ZH]
    for index, name in enumerate(names):
        folder = {0: FOLDER_EN, 1: EMOJI, len(names) - 1: FOLDER_ZH}.get(index, "")
        data = {"folder": folder} if folder else {}
        meta = store.create_board(name, kind="note" if index % 2 else "board", data=data)
        # 差整天数：差几个小时的话，「今天」「昨天」里各有几块要看测试在几点跑
        back = len(names) - 1 - index
        meta["updated"] = now - (back + 2) // 3 * DAY - back / 1000
        store.save_board(meta, [])
    for name in (ZH, EN, EMOJI, "旧的"):
        meta = store.create_board(name, make_current=False, data={"trashed": now - DAY})
        store.save_board(meta, [])


def nav(page, key):
    """白板库边栏里的一行：recent / all / trash / settings / folder:… / app:…。"""
    page.click(f'.lib-side [data-nav="{key}"]')
    page.wait_for_selector(f'.lib-side [data-nav="{key}"].current')


def app_boards(page, how):
    """应用的白板那一页读到什么：``how`` 是 loading（一直不回）/ failed / empty / many。"""

    def answer(route):
        if how == "loading":
            return  # 不回，请求挂着
        if how == "failed":
            route.fulfill(status=500, body="no")
            return
        boards = [
            {"id": f"b{n}", "name": name, "updated": time.time() - n * DAY}
            for n, name in enumerate([ZH, EN, EMOJI, "", *"abcdefgh"])
        ]
        route.fulfill(json={"boards": boards if how == "many" else [], "total": 200 if how == "many" else 0})

    page.unroute("**/api/spaces/**")
    page.route("**/api/spaces/**", answer)


# Mac 的窗口越小越难放下；大窗口由 test_ui_states.py 用平常的内容查，这里再走一遍只多花时间
mac_only_min = pytest.mark.parametrize("size_name", ["mac-min"])


@mac_only_min
def test_mac_editor_with_hard_content(browser, make_server, size_name):
    """Mac 编辑界面：顶栏上写满 64 个字的名字和文件夹、很多设备、几条消息叠着、各个右键菜单。"""
    server = make_server(prepare=crowded)
    size = MAC_SIZES[size_name]
    page = mac_window(
        browser,
        server.port,
        size,
        apps=APPS,
        data_dir="/Users/me/Library/Mobile Documents/com~apple~CloudDocs/" + FOLDER_ZH,
    )
    tour = Tour(page, f"{size_name}-hard")
    tour("editor")

    page.evaluate("(list) => __t.devicesSeen(list)", PHONE_BOOK[:1])
    tour("joined")  # 刚连上：消息条，顶栏上写着它的名字
    page.click("#status")
    tour("connect-one")
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    tour("connect-many")
    page.click('.panel-connect button:has-text("添加设备")')
    page.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    tour("connect-code")
    page.click('.panel-connect button:has-text("在 iPad 上安装白板")')
    tour("connect-install")
    row, copy = (page.locator(f".panel-connect .boxed{inner}").bounding_box()["height"] for inner in ("", " button"))
    assert row >= copy + 4, f"内容多、面板要滚的时候，地址那一行被压扁了：{row} 高，按钮就有 {copy}"
    page.keyboard.press("Escape")

    page.evaluate(
        "([a, b]) => { __t.say(`正在导入 ${a}.pdf…`, 'doc'); __t.say(`无法打开 ${b}${b}.pdf`, 'close');"
        " __t.say(['只能选择前 400 页', '将 PDF 拆分后分别导入']); __t.say('无法拷贝'); }",
        [ZH, EN],
    )
    tour("notices")
    page.click('#topbar button[aria-label="白板设置"]')
    tour("notices-and-settings")
    page.evaluate("() => __t.hush()")
    page.evaluate("() => { const p = document.querySelector('.panel-settings'); p.scrollTop = p.scrollHeight; }")
    tour("settings-end")
    page.click(".panel-settings .clear-btn")
    tour("clear")
    page.click('.dialog button[title="取消"]')

    draw(page, [(300, 300), (360, 380), (420, 300)], pointer_type="mouse")
    draw(page, [(440, 300), (480, 380), (500, 300)], pointer_type="mouse")
    wait_strokes(page, 2)
    page.click('#toolbar [aria-label="荧光笔"]')
    tour("highlighter")
    page.click('#toolbar [aria-label="选择"]')
    page.mouse.move(280, 280)
    page.mouse.down()
    page.mouse.move(560, 420, steps=6)
    page.mouse.move(280, 420, steps=6)
    page.mouse.up()
    page.wait_for_selector("#props .strip-note")
    tour("selected")
    x, y = page.evaluate("() => __t.strokeStart(0)")
    page.mouse.click(x, y, button="right")
    tour("selection-menu")
    page.click('.menu .menu-item:has-text("拷贝")')
    gone(page, ".menu")
    page.mouse.click(size[0] - 6, size[1] - 6, button="right")
    tour("paste-menu")
    page.keyboard.press("Escape")

    page.click('#toolbar [aria-label="文字"]')
    page.mouse.click(300, 420)
    page.wait_for_selector("#ui .text-editor", state="visible")
    page.keyboard.type("动量守恒")
    page.keyboard.press("Escape")
    page.mouse.click(310, 430, button="right")
    page.wait_for_selector(".menu")
    tour("text-menu")
    page.keyboard.press("Escape")
    page.wait_for_selector('#props [aria-label="颜色"]')
    tour("text-selected")

    tips = page.locator("#topbar [data-tip]:visible")
    for index in (0, tips.count() - 1):
        tips.nth(index).hover()
        page.wait_for_selector(".tipbox")
        tour(f"tip-{index and 'last' or 'first'}")
    tour.done()


@mac_only_min
def test_mac_library_with_hard_content(browser, make_server, size_name):
    server = make_server(prepare=crowded)
    size = MAC_SIZES[size_name]
    page = mac_window(browser, server.port, size, apps=APPS)
    tour = Tour(page, f"{size_name}-hard-library")
    open_gallery(page)
    page.mouse.move(size[0] / 2, size[1] - 4)  # 鼠标停在按钮上，过一会儿会出提示
    tour("folder-long")  # 打开时停在当前白板所在的文件夹
    nav(page, "recent")
    tour("recent")
    page.click('.lib-seg button[aria-label="以列表显示"]')
    tour("recent-list")
    nav(page, "all")
    page.click(".lib-sort")
    page.click('.menu .menu-item:has-text("手动排列")')
    tour("all-list")
    page.evaluate("() => { const s = document.querySelector('.lib-scroll'); s.scrollTop = s.scrollHeight; }")
    tour("all-list-end")
    page.click('.lib-seg button[aria-label="以图标显示"]')
    tour("all-grid")
    nav(page, "folder:空文件夹")
    tour("folder-empty")
    page.fill(".board-search", "第")
    tour("search")
    page.fill(".board-search", "")

    nav(page, "recent")
    board_menu(page)
    still(page)
    page.hover('.menu .menu-item:has-text("移到文件夹")')
    page.wait_for_selector('.menu[data-depth="1"]')
    tour("submenu")
    page.keyboard.press("Escape")
    cards = page.locator(".board-item")
    cards.nth(0).click()
    cards.nth(1).click(modifiers=["Meta"])
    tour("two-selected")
    cards.nth(1).click(button="right")
    tour("two-menu")
    page.keyboard.press("Escape")
    page.click(".lib-scroll", button="right", position={"x": 4, "y": 4})
    page.click('.menu .menu-item:has-text("新建白板")')
    tour("new-unanchored")
    page.keyboard.press("Escape")

    page.click(f'.lib-side [data-folder="{FOLDER_EN}"]', button="right")
    tour("folder-menu")
    page.click('.menu .menu-item:has-text("删除文件夹")')
    tour("folder-delete")
    page.click('.dialog button[title="取消"]')
    page.click(f'.lib-side [data-folder="{FOLDER_EN}"]', button="right")
    page.click('.menu .menu-item:has-text("重命名")')
    tour("folder-rename")
    page.fill(".lib-nav-edit", EMOJI)
    page.keyboard.press("Enter")
    tour("folder-rename-taken")
    page.evaluate("() => __t.hush()")
    page.keyboard.press("Escape")
    page.click('.lib-side button[aria-label="新建文件夹"]')
    tour("folder-new")
    page.keyboard.press("Escape")

    nav(page, "trash")
    tour("trash")
    page.click(".lib-trash-note button")
    tour("trash-empty-ask")
    page.click('.dialog button[title="取消"]')
    page.locator(".board-item").first.click(button="right")
    tour("trash-menu")
    page.click('.menu .menu-item:has-text("永久删除")')
    tour("trash-delete")
    page.click('.dialog button[title="取消"]')
    page.click('.lib-seg button[aria-label="以列表显示"]')
    tour("trash-list")

    paired = [{"id": f"d{i}", "name": one["label"], "synced": i * 1766200000} for i, one in enumerate(PHONE_BOOK)]
    page.route("**/api/pair/devices", lambda route: route.fulfill(json={"paired": paired}))
    nav(page, "settings")
    page.wait_for_selector(".lib-settings .pair-list .device-row")
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    tour("settings")
    page.locator(".pair-more").first.click()
    tour("pair-menu")
    page.click('.menu-item:has-text("重命名")')
    tour("pair-rename")
    page.keyboard.press("Escape")
    page.locator(".pair-more").first.click()
    page.click('.menu-item:has-text("移除…")')
    tour("pair-remove")
    page.click('.dialog button[title="取消"]')
    page.click('button:has-text("添加设备…")')
    page.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    tour("pair-add")
    page.keyboard.press("Escape")
    page.evaluate("() => { const s = document.querySelector('.lib-scroll'); s.scrollTop = s.scrollHeight; }")
    tour("settings-end")

    for how in ("loading", "failed", "empty", "many"):
        app_boards(page, how)
        nav(page, "recent")
        nav(page, f"app:{APPS[1]}")
        if how != "loading":
            page.wait_for_selector(".lib-main .board-item" if how == "many" else ".lib-main .gallery-empty")
        tour(f"app-{how}")
        nav(page, f"app:{APPS[0]}")
    tour.done()


@mac_only_min
def test_mac_documents_with_hard_content(browser, make_server, size_name):
    """几百页的 PDF：导入、导出对话框，删页的确认，滑条，出错和进行中的消息。"""
    server = make_server(prepare=crowded)
    page = mac_window(browser, server.port, MAC_SIZES[size_name])
    tour = Tour(page, f"{size_name}-hard-doc")
    page.route("**/api/doc/stage/*/*", lambda route: None)  # 缩略图一直没载入
    drop_pdf(page, f"{EN}{EN}.pdf", 401)
    page.wait_for_selector(".import-dialog .export-card")
    tour("import-loading")
    page.fill(".import-dialog .export-range-field", "1-5, 8, 11-13, 20-40, 55, 60, 70-90, 101, 120-300, 401-500")
    tour("import-range-error")
    page.fill(".import-dialog .export-range-field", "1-200")
    page.check('.import-dialog .export-radio:has-text("每页后面加一页空白") input')
    tour("import-range")
    was = page.evaluate("() => __t.board().id")
    page.click(".import-dialog .lib-btn.primary")
    page.wait_for_function("(id) => __t.board().id !== id && __t.board().kind === 'doc'", arg=was, timeout=20000)
    tour("opened")
    page.click('#topbar button[aria-label="白板设置"]')
    tour("settings")
    page.keyboard.press("Escape")
    x, y = page.evaluate("() => __t.lookAtPage(2)")
    page.mouse.click(x, y, button="right")
    page.click('.menu .menu-item:has-text("删除这一空白页")')
    tour("delete-page")
    page.click('.dialog button[title="取消"]')

    page.route("**/api/export*", lambda route: route.fulfill(status=500, body="no"))
    page.click('#topbar button[aria-label="导出"]')
    page.wait_for_selector(".export-card")
    tour("export")
    page.fill(".export-dialog .export-range-field", "1, 3, 5, 7, 9, 11, 13-200, 590-900")
    tour("export-range-error")
    page.click('.export-seg button:has-text("PNG")')
    tour("export-png")
    page.click('.export-seg button:has-text("WBZ")')
    tour("export-wbz")
    page.click('.export-footer button:has-text("取消")')
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    page.click("#status")
    tour("connect")
    tour.done()


@mac_only_min
def test_mac_export_with_hard_content(browser, make_server, size_name):
    """导出一块又高又宽的白板：几十页、纸张菜单、调整页框、正在导出和导出失败。"""

    def tall(config):
        crowded(config)
        store = BoardStore(config.data_dir)
        lines = [[100, n * 900, 1, 400, n * 900 + 200, 1, 700, n * 900 + 300, 1] for n in range(40)]
        strokes = [{"id": f"s{n}", "tool": "pen", "color": "#000000", "w": 4, "p": p} for n, p in enumerate(lines)]
        store.save_board(store.get_meta(store.current_id), strokes)

    server = make_server(prepare=tall)
    size = MAC_SIZES[size_name]
    page = mac_window(browser, server.port, size)
    tour = Tour(page, f"{size_name}-hard-export")
    page.click('#topbar button[aria-label="导出"]')
    page.wait_for_selector(".export-card >> nth=20")
    tour("many")
    page.click(".export-select")
    tour("paper-menu")
    page.keyboard.press("Escape")
    page.fill(".export-dialog .export-range-field", "90-99")
    tour("range-error")
    page.fill(".export-dialog .export-range-field", "")
    page.click('.export-seg button:has-text("整张长图")')
    tour("whole")
    page.click('.export-seg button:has-text("按页")')
    page.click('.export-paging button:has-text("调整")')
    page.wait_for_selector(".export-frame")
    tour("adjust")
    page.mouse.click(size[0] / 2, size[1] / 2)
    page.wait_for_selector(".export-frame.is-selected")
    tour("adjust-selected")
    page.click('.export-bar button:has-text("清空")')
    tour("adjust-empty")
    page.click('.export-bar button:has-text("自动分页")')
    page.click('.export-bar button:has-text("完成")')
    # Mac 窗口里由应用出文件、问存在哪：先不答，再答没有存成
    page.evaluate("() => { pywebview.api.export_doc = () => new Promise((answer) => (window.__answer = answer)); }")
    page.click(".export-footer .primary")
    page.wait_for_selector('.notice:has-text("正在导出…")')
    tour("exporting")
    page.evaluate("() => __answer(false)")
    page.wait_for_selector('.notice:has-text("导出失败")')
    page.wait_for_selector('.notice:has-text("正在导出…")', state="detached")
    tour("failed")
    tour.done()


def open_on_ipad(browser, port, size, user_agent=IPAD_UA, script=""):
    page = new_page(browser, viewport=size, user_agent=user_agent, touch=True)
    if script:
        page.add_init_script(script)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    if user_agent == IPAD_UA:
        page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    return page


# 在外壳里：多一个 webkit.messageHandlers.whiteboard（shell.js 的 inShell）
IN_SHELL = "window.webkit = { messageHandlers: { whiteboard: { postMessage() {} } } };"
PK_POP = "#pk-host .pk-pop[data-open]"
RENAME = '.more-row[aria-label="重命名"]'


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_editor_with_hard_content(browser, make_server, size_name):
    """iPad 编辑界面（装着外壳）：长名字、笔具盘的几种弹层、连接面板、套索和文字的菜单、尺子。"""
    server = make_server(prepare=crowded)
    page = open_on_ipad(browser, server.port, TOUCH_SIZES[size_name], script=IN_SHELL)
    enable_pk_picker(page)
    tour = Tour(page, f"{size_name}-hard")
    tour("editor")
    for tool, clicks in (("pen", 1), ("eraser", 2)):  # 点手里的那一支才出弹层
        for _ in range(clicks):
            page.click(f'#pk-host [data-tool="{tool}"]')
        page.wait_for_selector(PK_POP)
        tour(f"picker-{tool}")
    page.click('#pk-host [data-tool="pen"]')
    page.click('#pk-host [aria-label="更多颜色"]')
    for tab in ("grid", "spectrum", "sliders"):
        page.click(f'{PK_POP} [data-tab="{tab}"]')
        tour(f"picker-{tab}")
    page.click('#pk-host [aria-label="更多颜色"]')
    for side in ("left", "right"):  # 停在上面时盖住左上角那一条是有意的
        page.evaluate("(side) => __t.dockPicker(side)", side)
        tour(f"docked-{side}")
        open_more(page)
        tour(f"docked-{side}-more")
        close_more(page)
    page.evaluate("() => __t.minimizePicker('br')")
    page.wait_for_selector('#pk-host .pk-picker[data-state="minimized"]')
    tour("picker-minimized")
    page.evaluate("() => __t.dockPicker('bottom')")
    open_more(page)
    page.click(RENAME)
    page.wait_for_selector(".more-input")
    tour("more-rename")
    page.keyboard.press("Escape")
    close_more(page)

    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    page.route(
        "**/ipad/version",
        lambda route: route.fulfill(json={"ipa": True, "version": "1.4.0", "build": "20261221.091700"}),
    )
    page.tap("#status")
    page.wait_for_selector(".shell-app:not([hidden])", state="attached")
    tour("status-many")
    page.evaluate("() => { const p = document.querySelector('.panel-status'); p.scrollTop = p.scrollHeight; }")
    tour("status-many-end")
    page.tap("#status")
    gone(page, ".panel-status")
    page.evaluate(
        "([a, b]) => { __t.say(`正在导入 ${a}.pdf…`, 'doc'); __t.say(`无法打开 ${b}${b}.pdf`, 'close');"
        " __t.say(['笔迹被随手写打断', '在 iPad 设置的 Apple Pencil 中关闭随手写']); }",
        [ZH, EN],
    )
    tour("notices")
    page.evaluate("() => __t.hush()")

    pencil_stroke(page, [(120, 300), (160, 330), (200, 300)])
    wait_strokes(page, 1)
    page.click('#pk-host button[title="套索"]')
    pencil_stroke(page, [(80, 260), (240, 260), (240, 370), (80, 370), (80, 262)])
    page.wait_for_selector("#ui .selection-bar", state="visible")
    tour("lasso")
    finger_tap(page, '#ui .selection-bar button:has-text("拷贝")', hold_ms=80)
    pencil_stroke(page, [(TOUCH_SIZES[size_name][0] * 0.6, 600)])
    page.wait_for_selector('#ui .lasso-menu button:has-text("粘贴")')
    tour("lasso-paste")
    page.click('#pk-host button[title="尺子"]')
    page.wait_for_selector("#stage .ruler", state="visible")
    tour("ruler")
    page.click('#pk-host button[title="尺子"]')

    more_pick(page, "清空白板…")
    tour("clear")
    page.tap('.dialog button[title="取消"]')
    triple_tap_status(page)
    page.wait_for_selector("#rec:not([hidden])")
    tour("diagnostics")
    server.stop()
    page.wait_for_function("() => document.querySelector('#status').dataset.status === 'offline'", timeout=15000)
    if not page.locator(".panel-status").count():
        page.tap("#status")
    tour("offline")
    tour.done()


def middle(node):
    shape = node.bounding_box()
    return shape["y"] + shape["height"] / 2


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_library_with_hard_content(browser, make_server, size_name):
    server = make_server(prepare=crowded)
    size = TOUCH_SIZES[size_name]
    page = open_on_ipad(browser, server.port, size, script=IN_SHELL)
    tour = Tour(page, f"{size_name}-hard-library")

    def side(shown):
        if page.locator('.gallery[data-side="hidden"]').count() == shown:
            page.tap(".lib-show-side" if shown else HIDE_SIDE)

    def go(key):
        """iPad 竖着时选了一项边栏就收起，再选要先展开。"""
        side(True)
        page.tap(f'.lib-side [data-nav="{key}"]')

    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(".gallery.library")
    tour("folder-long")
    side(True)
    tour("side")
    go("recent")
    side(False)
    tour("recent")
    page.tap(".lib-view")
    page.tap('.menu .menu-item:has-text("列表")')
    go("all")
    side(False)
    page.tap(".lib-view")
    tour("sort")
    page.tap('.menu .menu-item:has-text("名称")')
    tour("list")
    # 分屏时也只有一行，搜索收成图标
    same = (".lib-back", ".search-box" if size[0] > 600 else ".lib-find", ".lib-view", ".lib-new")
    middles = [middle(page.locator(f".lib-head {one}")) for one in same]
    assert max(middles) - min(middles) < 2, f"顶上的按钮和搜索不在一行：{middles}"
    page.tap(".lib-view")
    page.tap('.menu .menu-item:has-text("图标")')
    if size[0] < 600:
        page.tap(".lib-find")
    page.fill(".board-search", EN)
    tour("search")
    page.fill(".board-search", "查无此板")
    tour("search-empty")
    if size[0] < 600:
        page.tap('.lib-head button:has-text("取消")')
    else:
        page.fill(".board-search", "")
    go("recent")

    still(page)
    board = page.locator(".board-card").first.bounding_box()
    finger_hold(page, board["x"] + 60, board["y"] + 60, 700)
    page.wait_for_selector(".menu")
    tour("menu")
    still(page)
    # 从卡片停下的位置量，不是从正在落回去、还大一圈的卡片上量
    left = page.locator(".menu").bounding_box()["x"]
    assert abs(left - board["x"] - 12) < 0.1, f"菜单左边 {left}，卡片左边 {board['x']}"
    page.tap('.menu .menu-item:has-text("移到文件夹")')
    page.wait_for_selector('.menu[data-depth="1"]')
    # 子菜单开着时，上一级那一行一直有底色（手指早就抬起来了）
    page.wait_for_function(
        "() => { const row = document.querySelector('.menu-item.open');"
        " return !row.matches(':active') && getComputedStyle(row).backgroundColor !== 'rgba(0, 0, 0, 0)'; }",
        timeout=3000,
    )
    tour("submenu")
    # 放不下的文件夹用手指滚得到
    last = page.locator('.menu[data-depth="1"] .menu-item').last
    assert not last.is_visible() or last.bounding_box()["y"] > size[1]
    sub = page.locator('.menu[data-depth="1"]').bounding_box()
    x, y = sub["x"] + sub["width"] / 2, sub["y"] + sub["height"] / 2
    finger_drag(page, (x, y + 200), (x, y - 200))
    page.wait_for_function("() => document.querySelector('.menu[data-depth=\"1\"]').scrollTop > 100")
    page.keyboard.press("Escape")
    finger_hold(page, board["x"] + 60, board["y"] + 60, 700)
    page.tap('.menu .menu-item:has-text("重命名")')
    page.wait_for_selector(".board-name.editing")
    tour("rename")
    page.keyboard.press("Escape")

    side(True)
    page.tap(".lib-new-folder")
    tour("folder-new")
    page.keyboard.press("Escape")
    go("folder:空文件夹")
    tour("folder-empty")
    side(True)
    page.locator(f'.lib-side [data-folder="{FOLDER_EN}"]').scroll_into_view_if_needed()
    finger_tap(page, f'.lib-side [data-folder="{FOLDER_EN}"]', hold_ms=700)
    page.wait_for_selector(".menu")
    tour("folder-menu")
    page.tap('.menu .menu-item:has-text("删除文件夹")')
    tour("folder-delete")
    page.tap('.dialog button[title="取消"]')
    go("trash")
    tour("trash")
    go("settings")
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    tour("settings")
    app_boards(page, "many")
    go(f"app:{APPS[1]}")
    page.wait_for_selector(".lib-main .board-item")
    tour("app-many")
    tour.done()


def test_the_ipad_library_keeps_one_row_of_buttons_next_to_the_sidebar(browser, make_server):
    """横着拿小一点的 iPad（1024 宽），边栏开着、返回上的白板名很长：新建白板不掉到下一行。"""
    page = open_on_ipad(browser, make_server(prepare=crowded).port, (1024, 768))
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector('.gallery.library:not([data-side="hidden"])')
    page.tap('.lib-side [data-nav="all"]')  # 有排序按钮的一页
    same = (".lib-back", ".search-box", ".lib-view", ".lib-new")
    middles = [middle(page.locator(f".lib-head {one}")) for one in same]
    assert max(middles) - min(middles) < 2, f"顶上的按钮不在一行：{middles}"


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_documents_with_hard_content(browser, make_server, size_name):
    """iPad 上的导入、导出对话框，文档板的「更多」和页菜单。"""
    server = make_server(prepare=crowded)
    page = open_on_ipad(browser, server.port, TOUCH_SIZES[size_name])
    enable_pk_picker(page)
    tour = Tour(page, f"{size_name}-hard-doc")
    page.route("**/api/doc/stage/*/*", lambda route: None)
    page.tap('#topleft button[aria-label="白板库"]')
    page.tap(".lib-new")
    with page.expect_file_chooser() as chooser:
        page.tap('.lib-new-panel button:has-text("导入 PDF 或图片…")')
    pdf = base64.b64decode(pdf_base64(401))
    chooser.value.set_files({"name": f"{EN}{EN}.pdf", "mimeType": "application/pdf", "buffer": pdf})
    page.wait_for_selector(".import-dialog .export-card")
    tour("import-loading")
    page.fill(".import-dialog .export-range-field", "1-5, 8, 11-13, 20-40, 55, 60, 70-90, 101, 120-300, 401-500")
    tour("import-range-error")
    page.fill(".import-dialog .export-range-field", "1-300")
    was = page.evaluate("() => __t.board().id")
    page.tap(".import-dialog .lib-btn.primary")
    page.wait_for_function("(id) => __t.board().id !== id && __t.board().kind === 'doc'", arg=was, timeout=20000)
    tour("opened")
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    page.tap("#status")
    tour("status")
    page.tap("#status")
    more_pick(page, "在这一页后面插入空白页")
    open_more(page)
    tour("more")
    close_more(page)
    more_pick(page, "导出…")
    page.wait_for_selector(".export-card")
    tour("export")
    page.fill(".export-dialog .export-range-field", "1, 3, 5, 7, 9, 11, 13-200, 590-900")
    tour("export-range-error")
    page.tap('.export-footer button:has-text("取消")')
    tour.done()


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_pairing(browser, server, make_app, size_name):  # noqa: F811
    """iPad App 里和 Mac 配对的几处：Mac 名字很长、还有很多设备、存储空间不够、PDF 没有下载。"""
    app = make_app(server.port)
    app.absent = {upload_doc(server.port, ZH)}
    upload_doc(server.port, "第三章")
    page = open_app(browser, app, own=True, paired=None, nearby=EN)
    width, height = TOUCH_SIZES[size_name]
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("() => window.whiteboardShell.hello({ shellVersion: '1.3.9', bridge: 1, active: true })")
    tour = Tour(page, f"{size_name}-hard-pair")
    away = {"name": f"{EN}.local", "here": False, "full": True, "left": 3}

    page.tap("#status")
    page.wait_for_selector(".panel-status")
    tour("panel-none")
    tell(page, **paired(**away))
    tour("panel-away")
    tell(page, **paired(**{**away, "synced": 0, "seen": 1032, "total": 2400}))
    tour("panel-first")
    page.tap("#status")
    gone(page, ".panel-status")
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(".gallery.library")
    tour("absent")
    if page.locator('.gallery[data-side="hidden"]').count():
        page.tap(".lib-show-side")
    tour("syncing")
    page.tap('.lib-side [data-nav="settings"]')
    tell(page, **paired(**away))
    page.wait_for_selector(".lib-settings .pair-more")
    tour("settings")
    page.tap(".lib-settings .pair-more")
    page.wait_for_selector(".menu")
    tour("menu")
    page.tap(".menu .menu-item")
    page.wait_for_selector(".dialog")
    tour("remove")
    tour.done()
