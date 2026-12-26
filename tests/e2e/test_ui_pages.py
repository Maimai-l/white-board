"""白板编辑界面和白板库以外的样子：读不全的白板、全空的白板库、拖文件进来、别的平板和浏览器，
以及单独的几页（找不到 Mac、速写、iPad 安装页、Mac 窗口打不开时的说明）。检查什么见 ui_check.py。
"""

from __future__ import annotations

import pytest

from e2e.screen import shot
from e2e.support import (
    IPAD_UA,
    TABLET_UA,
    gone,
    new_page,
    open_gallery,
    triple_tap_status,
    wait_online,
)
from e2e.test_locked import damaged, newer_version, serve_locked
from e2e.test_ui_hard import APPS, EN, FOLDER_EN, PHONE_BOOK, ZH, app_boards, crowded, nav, open_on_ipad
from e2e.ui_check import MAC_SIZES, TOUCH_SIZES, Tour, check, mac_window
from whiteboard import app as mac_app
from whiteboard import ipadshell
from whiteboard import server as server_module

# 应用自己建一块白板（packages/inksync 的嵌入手写板）
APP_BOARD = """async ([space, name]) => {
  const { createInkPad } = await import('/inksync/inkpad.js');
  const at = document.createElement('div');
  document.body.append(at);
  const pad = createInkPad(at, { space, board: 'q1', create: { name } });
  while (pad.status !== 'online') await new Promise(requestAnimationFrame);
  pad.destroy();
  at.remove();
}"""
DRAG_FILE = """([sel, name]) => {
  const data = new DataTransfer();
  data.items.add(new File(['x'], name, { type: 'application/pdf' }));
  const at = document.querySelector(sel);
  const box = at.getBoundingClientRect();
  at.dispatchEvent(new DragEvent('dragover', { dataTransfer: data, bubbles: true, cancelable: true,
    clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 }));
}"""


@pytest.mark.parametrize("why", ["newer", "corrupt"])
def test_locked_board(browser, make_server, monkeypatch, why):
    """读不全的白板：Mac 上能「仍然编辑」，没有权限的 iPad 上只有说明。"""
    server, _path = serve_locked(make_server, newer_version if why == "newer" else damaged)
    problems = []
    page = mac_window(browser, server.port, MAC_SIZES["mac-min"], joined=False)
    page.wait_for_selector(".dialog.locked")
    problems += check(page, f"mac-min-locked-{why}")
    monkeypatch.setattr(server_module, "permissions", lambda request: frozenset({"export"}))
    ipad = new_page(browser, viewport=TOUCH_SIZES["ipad-portrait"], user_agent=IPAD_UA, touch=True)
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    ipad.wait_for_selector(".dialog.locked")
    problems += check(ipad, f"ipad-portrait-locked-{why}", dark=True)
    assert not problems, "\n".join(problems)


def test_empty_library(browser, server):
    """一块白板都没有写过：各处都是空的。"""
    page = mac_window(browser, server.port, MAC_SIZES["mac-min"], apps=[])
    tour = Tour(page, "mac-min-empty")
    open_gallery(page)
    for key in ("recent", "all", "trash"):
        nav(page, key)
        tour(key)
    page.click('.lib-seg button[aria-label="以列表显示"]')
    tour("trash-list")
    page.click('.lib-side button[aria-label="新建文件夹"]')
    tour("new-folder")
    page.keyboard.press("Escape")
    tour.done()

    ipad = open_on_ipad(browser, server.port, TOUCH_SIZES["ipad-portrait"])
    tour = Tour(ipad, "ipad-portrait-empty", dark=True)
    ipad.tap('#topleft button[aria-label="白板库"]')
    ipad.tap(".lib-show-side")
    ipad.tap('.lib-side [data-nav="trash"]')
    tour("trash")
    tour.done()


def test_dragging_a_file_over_the_window(browser, make_server):
    """拖着文件经过：白板里、白板库里、文件夹那一行上。"""
    server = make_server(prepare=crowded)
    page = mac_window(browser, server.port, MAC_SIZES["mac-min"], apps=APPS)
    tour = Tour(page, "mac-min-drag")
    page.evaluate(DRAG_FILE, ["#stage", f"{ZH}.pdf"])
    page.wait_for_selector(".drop-zone.in-board")
    tour("board")
    page.evaluate("() => document.querySelector('#stage').dispatchEvent(new DragEvent('dragleave', { bubbles: true }))")
    open_gallery(page)
    page.mouse.move(780, 540)  # 别停在返回按钮上，等下会冒出它的提示
    page.evaluate(DRAG_FILE, [".lib-scroll", f"{ZH}.pdf"])
    page.wait_for_selector(".drop-zone.in-library")
    tour("library")
    # 底下的卡片和白板名一点都不透出来：提示以外的地方是一整片纯色
    zone, words = (page.locator(one).bounding_box() for one in (".drop-zone.in-library", ".drop-zone-card"))
    above = (zone["x"] + 12, zone["y"] + 12, zone["x"] + zone["width"] - 12, words["y"] - 8)
    for picked in ("light", "dark"):
        page.emulate_media(color_scheme=picked)
        colors = shot(page, above).getcolors(1 << 20)
        spread = max(max(c[1][i] for c in colors) - min(c[1][i] for c in colors) for i in range(3))
        assert spread <= 1, f"{picked}：提示底下透出了别的东西，颜色差 {spread}"  # 混色取整会差 1
    page.emulate_media(color_scheme="light")
    page.evaluate(DRAG_FILE, [f'.lib-side [data-folder="{FOLDER_EN}"]', f"{EN}.pdf"])
    page.wait_for_selector(".lib-nav.drop-target")
    tour("folder")
    tour.done()


@pytest.mark.parametrize("size_name", ["mac-min", "ipad-portrait"])
def test_looking_at_a_board_of_an_app(browser, make_server, size_name):
    """从白板库里打开应用的白板，只读看；打不开时标题换成一句话。"""
    server = make_server(prepare=crowded)
    touch = size_name != "mac-min"
    if touch:
        page = open_on_ipad(browser, server.port, TOUCH_SIZES[size_name])
    else:
        page = mac_window(browser, server.port, MAC_SIZES[size_name], apps=APPS)
    tour = Tour(page, f"{size_name}-viewer", dark=True)

    def view(label, title):
        open_gallery(page)
        if touch:
            page.tap(".lib-show-side")
        page.click(f'.lib-side [data-nav="app:{APPS[1]}"]')
        page.locator(".lib-main .board-item").first.dblclick()
        page.wait_for_selector(f'.app-viewer-title:has-text("{title}")')
        tour(label)

    page.evaluate(APP_BOARD, [APPS[1], ZH])
    view("app-board", ZH)
    page.reload()
    wait_online(page)
    app_boards(page, "many")  # 列出来的白板其实都不在
    view("app-board-failed", "无法打开这块白板")
    tour.done()


@pytest.mark.parametrize("size_name", ["mac-min", "ipad-portrait"])
def test_diagnostics(browser, server, size_name):
    """诊断面板和录制条。"""
    if size_name == "mac-min":
        page = mac_window(browser, server.port, MAC_SIZES[size_name])
    else:
        page = open_on_ipad(browser, server.port, TOUCH_SIZES[size_name])
    triple_tap_status(page)
    page.wait_for_selector("#rec:not([hidden])")
    tour = Tour(page, f"{size_name}-diagnostics", dark=True)
    tour("open")
    tour.done()


def test_copied_toast_and_someone_else_typing(browser, server):
    """拷贝之后的按钮、导出之后的对勾；别的设备正在编辑的那块文字上的「正在编辑」。"""
    page = mac_window(browser, server.port, MAC_SIZES["mac-min"])
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=f"http://127.0.0.1:{server.port}")
    # 它们只在屏幕上留一会儿：查完之前不让它走
    page.evaluate(
        "() => { const later = setTimeout; window.setTimeout = (fn, ms, ...rest) => later(fn, ms > 1000 ? ms * 100 : ms, ...rest); }"
    )
    tour = Tour(page, "mac-min-toast")
    page.click("#status")
    page.click('.panel-connect button:has-text("拷贝")')
    page.wait_for_selector('.panel-connect button:has-text("已拷贝")')
    tour("copied")
    page.keyboard.press("Escape")
    page.route("**/api/export/*", lambda route: route.fulfill(body="%PDF-", content_type="application/pdf"))
    page.click('#topbar button[aria-label="导出"]')
    page.wait_for_selector(".export-card")
    page.click('.export-footer button:has-text("导出 PDF")')
    page.wait_for_selector(".toast")
    tour("exported")
    tour.done()

    other = open_on_ipad(browser, server.port, TOUCH_SIZES["ipad"], user_agent=TABLET_UA)
    writer = new_page(browser, viewport=MAC_SIZES["mac-min"])
    writer.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(writer)
    writer.click('#toolbar [aria-label="文字"]')
    writer.mouse.click(300, 300)
    writer.wait_for_selector("#ui .text-editor", state="visible")
    writer.keyboard.type("动量守恒")
    other.wait_for_selector("#ui .text-lock", state="visible")
    problems = check(other, "tablet-text-lock")
    assert not problems, "\n".join(problems)


def test_tablet_without_picker_with_hard_content(browser, make_server):
    """别的平板：普通工具栏、颜色和粗细、橡皮、更多、连接。"""
    server = make_server(prepare=crowded)
    page = new_page(browser, viewport=(1024, 768), user_agent=TABLET_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    tour = Tour(page, "tablet-hard")
    tour("editor")
    for name, tool in (("pen", "钢笔"), ("eraser", "橡皮擦")):
        page.tap(f'#toolbar [aria-label="{tool}"]')
        page.tap('#toolbar button[title="颜色与粗细"]')
        page.wait_for_selector(".popover")
        tour(f"popover-{name}")
        page.keyboard.press("Escape")
        gone(page, ".popover")
    page.tap('#toolbar button[title="更多"]')
    tour("more")
    page.keyboard.press("Escape")
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", PHONE_BOOK)
    page.tap("#status")
    tour("status")
    tour.done()


@pytest.mark.parametrize("size", [(800, 560), (1440, 900)])
def test_plain_browser(browser, make_server, size):
    """电脑上的浏览器：没有本地接口，设置页是「连接」卡片。"""
    server = make_server(prepare=crowded)
    page = new_page(browser, viewport=size)
    page.goto(f"http://127.0.0.1:{server.port}/")
    wait_online(page)
    tour = Tour(page, f"browser-{size[0]}")
    tour("editor")
    page.click('#topbar button[aria-label="白板设置"]')
    tour("settings")
    page.keyboard.press("Escape")
    open_gallery(page)
    tour("library")
    nav(page, "settings")
    tour("library-settings")
    tour.done()


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
@pytest.mark.page_errors("载入失败，别的照常")
def test_mac_not_found_page(browser, server, size_name):
    page = new_page(browser, viewport=TOUCH_SIZES[size_name], user_agent=IPAD_UA, touch=True)
    problems = []
    for scheme in ("light", "dark"):  # 颜色在出现时就定了，换深浅色要重新打开
        page.emulate_media(color_scheme=scheme)
        page.route("**/static/js/app.js", lambda route: route.abort())
        page.route("**/inksync/version.js", lambda route: route.abort())  # Mac 一直没有回音，不自己重新载入
        page.goto(f"http://127.0.0.1:{server.port}/?role=ipad", wait_until="commit")
        page.wait_for_function("() => document.querySelector('#mac-lost button')?.disabled === false")
        problems += check(page, f"{size_name}-mac-lost-{scheme}", dark=False)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size", [(320, 480), (420, 360)])
def test_sketch_page_troubles(browser, server, monkeypatch, size):
    """速写页：写了几笔、断线、说明为什么打不开。"""
    page = new_page(browser, viewport=size)
    page.goto(f"http://127.0.0.1:{server.port}/sketch")
    page.wait_for_function("() => window.sketchPad && sketchPad.status === 'online'")
    tour = Tour(page, f"sketch-{size[0]}")
    box = page.locator("#pad").bounding_box()
    page.evaluate("() => sketchPad.on('view', () => (window.refitted = true))")
    page.mouse.move(box["x"] + 60, box["y"] + 80)
    page.mouse.down()
    page.mouse.move(box["x"] + 200, box["y"] + 160, steps=6)
    page.mouse.up()
    page.wait_for_function("() => window.refitted")  # 抬笔后稍等才缩放到看得见全部笔迹
    tour("ink")
    monkeypatch.setattr(server_module, "permissions", lambda request: frozenset())
    denied = new_page(browser, viewport=size)
    denied.goto(f"http://127.0.0.1:{server.port}/sketch")
    denied.wait_for_selector("#notice[data-kind='error']")
    tour.problems += check(denied, f"sketch-{size[0]}-denied")
    server.stop()
    page.wait_for_selector('#status[data-state="offline"]')
    tour("offline")
    tour.done()


def test_ipad_install_page(browser, monkeypatch, tmp_path):
    """``/ipad``：带着外壳的版本和没带的，手机宽度和 iPad 宽度，主机名很长。"""
    page = new_page(browser, viewport=(390, 844), user_agent=IPAD_UA, touch=True)
    problems = []
    host = "zhang-san-de-macbook-pro-16-inch-2026-school-edition.local"
    for name, ipa in (("bundled", tmp_path / "x.ipa"), ("missing", None)):
        monkeypatch.setattr(ipadshell, "ipa_path", lambda ipa=ipa: ipa)
        page.set_content(ipadshell.install_page(host, 58743, "https://github.com/Maimai-l/white-board/releases"))
        for width in (390, 820):
            page.set_viewport_size({"width": width, "height": 844})
            problems += check(page, f"install-{name}-{width}")
    assert not problems, "\n".join(problems)


def test_mac_window_without_a_board(browser):
    """白板起不来时窗口里的说明，和等着打开时的那一页。"""
    page = new_page(browser, viewport=(520, 260))
    message = "端口 8899 被占用\n换一个端口：在终端运行 python run.py --port 8900"
    message += f"\n/Users/me/Library/Logs/{EN}{EN}/whiteboard.log"  # 没有空格的长路径也要折行
    pages = {"error": mac_app._error_page(message), "error-main": mac_app._error_page(message, main=True)}
    for backing_up in (False, True):
        pages[f"waiting-{backing_up}"] = mac_app._waiting_page(backing_up)
    problems = []
    for name, html in pages.items():
        page.set_content(html)
        for size in ((520, 260), MAC_SIZES["mac-min"]):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            problems += check(page, f"mac-page-{name}-{size[0]}", dark=True)
        page.emulate_media(color_scheme="dark")
        assert page.evaluate("() => getComputedStyle(document.body).backgroundColor") == "rgb(28, 28, 30)", name
        page.emulate_media(color_scheme="light")
    assert not problems, "\n".join(problems)
