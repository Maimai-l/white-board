"""界面的每个状态都摆出来检查一遍，并且截图存档（test-results/ui-states/）。

检查什么写在 ui_check.py 开头。这里摆的是平常的内容，很长的名字、很多项、空的、出错的在
test_ui_hard.py。哪个菜单、面板摆在哪个状态里，登记在 ui_surfaces.json。

每个弹出层都要能点外面关上、按 Esc 关上。窗口尺寸取 Mac 窗口允许的最小尺寸
（800 × 560，见 app.py）和常见的大尺寸，iPad 横竖两种。
"""

from __future__ import annotations

import time

import pytest
from PIL import Image, ImageDraw

from e2e.more import close_more, more_pick, open_more
from e2e.screen import settle
from e2e.support import (
    IPAD_UA,
    TABLET_UA,
    board_menu,
    draw,
    finger_hold,
    go_offline,
    menu_pick,
    new_page,
    open_mac,
    open_gallery,
    wait_online,
    wait_strokes,
)
from e2e.test_text_on_lines import follow, open_paper, window
from e2e.ui_check import MAC_SIZES, TOUCH_SIZES, Tour, check, closes, mac_window, still
from lined_pdf import ROWS
from picture_help import encoded
from whiteboard.store import BoardStore


def few(config):
    """三块白板（一块在文件夹「数学」里），还有一块在回收站里。"""
    store = BoardStore(config.data_dir)
    store.create_folder("数学")
    store.create_board("", kind="note", data={"folder": "数学"})
    store.create_board("", kind="note", make_current=False, data={"trashed": time.time()})
    store.create_board("", kind="note")


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_editor_states(browser, make_server, size_name):
    size = MAC_SIZES[size_name]
    page = mac_window(browser, make_server(prepare=few).port, size)
    problems = []
    w, h = size
    blank = (w // 2, h // 2 - 40)
    draw(page, [(300, 300), (420, 360), (520, 300)], pointer_type="mouse")
    wait_strokes(page, 1)
    problems += check(page, f"{size_name}-editor")

    page.click('#toolbar button[aria-label="橡皮擦"]')
    problems += check(page, f"{size_name}-eraser")
    page.click('#toolbar button[aria-label="选择"]')
    problems += check(page, f"{size_name}-lasso")
    page.click('#toolbar button[aria-label="钢笔"]')

    still(page)
    page.click("#zoombar .zoom-val")
    problems += check(page, f"{size_name}-zoom-menu")
    page.keyboard.press("Escape")

    page.click('#topbar button[aria-label="白板设置"]')
    problems += check(page, f"{size_name}-settings")
    page.keyboard.press("Escape")
    page.click("#status")
    page.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    problems += check(page, f"{size_name}-connect")
    page.keyboard.press("Escape")

    page.click('#topbar button[aria-label="白板设置"]')
    page.click(".panel-settings .clear-btn")
    problems += check(page, f"{size_name}-confirm")
    page.click('.dialog button[title="取消"]')

    page.evaluate("() => __t.say('正在导入 一份很长很长的文件名字.pdf…', 'doc')")
    problems += check(page, f"{size_name}-notice")
    page.evaluate("() => __t.hush()")

    page.click('#topbar button[aria-label="导出"]')
    page.wait_for_selector(".export-card")
    problems += check(page, f"{size_name}-export")
    page.click('.export-seg button:has-text("整张长图")')
    problems += check(page, f"{size_name}-export-whole")
    page.click('.export-seg button:has-text("WBZ")')
    problems += check(page, f"{size_name}-export-wbz")
    page.click('.export-seg button:has-text("PNG")')
    page.click('.export-seg button:has-text("按页")')
    problems += check(page, f"{size_name}-export-png")
    page.click('.export-paging button:has-text("调整")')
    page.wait_for_selector(".export-frame")
    problems += check(page, f"{size_name}-export-adjust")
    page.click('.export-bar button:has-text("完成")')
    page.click('.export-footer button:has-text("取消")')

    # 拖着文件经过白板
    page.evaluate("""() => { const d = new DataTransfer(); d.items.add(new File(['x'], 'a.pdf', {type: 'application/pdf'}));
        document.getElementById('stage').dispatchEvent(new DragEvent('dragover', {dataTransfer: d, bubbles: true, cancelable: true})); }""")
    problems += check(page, f"{size_name}-drop")
    page.evaluate("() => document.querySelector('#stage').dispatchEvent(new DragEvent('dragleave', { bubbles: true }))")
    page.wait_for_selector(".drop-zone", state="detached")

    # 按 Esc 关掉面板之后，按钮上不留焦点框
    page.click('#topbar button[aria-label="白板设置"]')
    page.keyboard.press("Escape")
    assert page.evaluate("() => !document.activeElement.closest('#topbar')"), "按 Esc 之后焦点还留在顶栏按钮上"

    # 弹出层都能按 Esc、点外面关上
    problems += closes(page, lambda: page.click("#zoombar .zoom-val"), ".menu", blank, size_name)
    problems += closes(page, lambda: page.click('#topbar button[aria-label="白板设置"]'), ".panel", blank, size_name)
    problems += closes(page, lambda: page.click("#status"), ".panel", blank, size_name)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_library_states(browser, make_server, size_name):
    size = MAC_SIZES[size_name]
    page = mac_window(browser, make_server(prepare=few).port, size)
    w, h = size
    problems = []
    open_gallery(page)
    problems += check(page, f"{size_name}-library-recent")
    board_menu(page)
    problems += check(page, f"{size_name}-library-menu")
    assert page.locator('.menu .menu-item:has-text("数学")').is_visible(), "文件夹少的时候直接列在菜单里"
    page.keyboard.press("Escape")
    page.mouse.click(w - 40, h - 40, button="right")
    problems += check(page, f"{size_name}-library-background-menu")
    page.keyboard.press("Escape")
    page.click('.lib-side .lib-nav[data-folder="数学"]', button="right")
    problems += check(page, f"{size_name}-library-folder-menu")
    page.keyboard.press("Escape")
    page.click(".lib-new")
    problems += check(page, f"{size_name}-library-new")
    page.keyboard.press("Escape")

    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("全部白板"))')
    page.click(".lib-sort")
    problems += check(page, f"{size_name}-library-sort")
    page.keyboard.press("Escape")
    page.click('.lib-seg button[aria-label="以列表显示"]')
    problems += check(page, f"{size_name}-library-list")
    page.click('.lib-seg button[aria-label="以图标显示"]')
    page.click('.lib-side .lib-nav[data-folder="数学"]')
    problems += check(page, f"{size_name}-library-folder")
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("回收站"))')
    problems += check(page, f"{size_name}-library-trash")
    page.click(".board-search")
    page.keyboard.type("查无此板")
    problems += check(page, f"{size_name}-library-search-empty")
    page.keyboard.press("Escape")
    page.click('.lib-side button[aria-label="新建文件夹"]')
    problems += check(page, f"{size_name}-library-new-folder")
    page.keyboard.press("Escape")
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("最近"))')
    board_menu(page)
    menu_pick(page, "重命名")
    problems += check(page, f"{size_name}-library-rename")
    page.keyboard.press("Escape")
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("设置"))')
    page.wait_for_function("() => document.querySelector('.lib-settings .connect-qr')?.naturalWidth > 0")
    problems += check(page, f"{size_name}-library-settings")
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("最近"))')

    blank = (w - 40, h - 40)
    problems += closes(page, lambda: board_menu(page), ".menu", blank, f"{size_name}-library")
    problems += closes(page, lambda: page.click(".lib-new"), ".lib-new-panel", blank, f"{size_name}-library")
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("全部白板"))')
    problems += closes(page, lambda: page.click(".lib-sort"), ".menu", blank, f"{size_name}-library")

    # 文件夹多了，移到文件夹收进子菜单
    page.evaluate("() => __t.newFolders(9)")
    page.wait_for_selector('.lib-side [data-folder="第 9 章"]')
    board_menu(page)
    page.hover('.menu .menu-item:has-text("移到文件夹")')
    page.wait_for_selector('.menu .menu-item:has-text("第 9 章")')
    problems += check(page, f"{size_name}-library-submenu")
    page.keyboard.press("Escape")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_browser_on_a_computer_library_settings(browser, server, size_name):
    """电脑上的浏览器（没有本地接口）的设置，另有一台 iPad 连着：和 Mac 应用里的不是同一版。"""
    w, h = MAC_SIZES[size_name]
    page = new_page(browser, viewport=(w, h))
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(page)
    tablet = new_page(browser, viewport=(1024, 768), user_agent=TABLET_UA, touch=True)
    tablet.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(tablet)
    page.bring_to_front()
    open_gallery(page)
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("设置"))')
    page.wait_for_selector(".lib-settings .device-go")
    problems = check(page, f"{size_name}-browser-library-settings")
    assert not problems, "\n".join(problems)


@pytest.mark.webkit
@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_states(browser, server, size_name):
    size = TOUCH_SIZES[size_name]
    page = new_page(browser, viewport=size, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    problems = check(page, f"{size_name}-editor")
    open_more(page)
    problems += check(page, f"{size_name}-more")
    close_more(page)
    page.tap("#status")
    problems += check(page, f"{size_name}-status")
    page.keyboard.press("Escape")
    more_pick(page, "导出…")
    page.wait_for_selector(".export-card")
    problems += check(page, f"{size_name}-export")
    page.tap('.export-footer button:has-text("取消")')
    page.tap('#topleft button[aria-label="白板库"]')
    page.wait_for_selector(".gallery.library")
    problems += check(page, f"{size_name}-library")
    page.tap(".lib-new")
    problems += check(page, f"{size_name}-library-new")
    page.keyboard.press("Escape")
    assert not problems, "\n".join(problems)


def test_tablet_without_picker_states(browser, server):
    """别的平板：普通工具栏，「更多」的内容和笔具盘里的一样。"""
    page = new_page(browser, viewport=(1024, 768), user_agent=TABLET_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    problems = check(page, "tablet-editor")
    page.tap('#toolbar button[title="更多"]')
    problems += check(page, "tablet-more")
    page.tap("#stage", position={"x": 500, "y": 300})
    page.wait_for_selector(".panel-more", state="detached")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size", [(420, 360), (640, 420)])
def test_sketch_page_states(browser, server, size):
    """速写页：插件弹出页（420×360）和单独打开的窗口。"""
    page = new_page(browser, viewport=size)
    page.goto(f"http://127.0.0.1:{server.port}/sketch")
    page.wait_for_function("() => window.sketchPad && sketchPad.status === 'online'")
    problems = check(page, f"sketch-{size[0]}x{size[1]}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_import_and_page_states(browser, server, size_name):
    """导入对话框、页的右键菜单、空白页（docs/backlog/014-import-pages.md）。"""
    from e2e.test_doc_pages import drop_pdf, page_point, wait_doc

    size = MAC_SIZES[size_name]
    page = mac_window(browser, server.port, size)
    w, h = size
    problems = []
    before = page.evaluate("() => __t.board().id")
    drop_pdf(page, "高等数学 上册.pdf", 12)
    page.wait_for_function(
        # 数着有 4 张画好的：对话框还没出来时一张都没有，「都画好了」也成立
        "() => [...document.querySelectorAll('.import-dialog .export-thumb-image')]"
        ".filter((i) => i.complete && i.naturalWidth > 0).length >= 4",
        timeout=20000,
    )
    problems += check(page, f"{size_name}-import")
    page.fill(".import-dialog .export-range-field", "3-15")
    problems += check(page, f"{size_name}-import-range-error")
    page.fill(".import-dialog .export-range-field", "3-5")
    page.check('.import-dialog .export-radio:has-text("每页后面加一页空白") input')
    problems += check(page, f"{size_name}-import-range")
    page.click(".import-dialog .lib-btn.primary")
    wait_doc(page, before)

    x, y = page_point(page, 1)
    page.mouse.click(x, y, button="right")
    problems += check(page, f"{size_name}-page-menu-blank")
    page.keyboard.press("Escape")
    x, y = page_point(page, 0)
    page.mouse.click(x, y, button="right")
    problems += check(page, f"{size_name}-page-menu")
    page.keyboard.press("Escape")
    page.wait_for_selector(".menu", state="detached")
    page_point(page, 1, fraction=0.5)
    problems += check(page, f"{size_name}-doc-blank-page")
    problems += closes(
        page, lambda: page.mouse.click(x, y, button="right"), ".menu", (w - 30, h - 30), f"{size_name}-page-menu"
    )
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_page_scrubber_states(browser, server, size_name):
    """文档白板右边的页码滑条：拖动时的样子（docs/backlog/015-page-scrubber.md 的设计稿）。"""
    from e2e.test_page_scrubber import box, doc_board, wait_state

    size = MAC_SIZES[size_name]
    page = mac_window(browser, server.port, size)
    w, _h = size
    doc_board(page)
    track = box(page, ".scrubber")
    page.mouse.move(w - 6, track["y"] + 40)
    wait_state(page, "active")
    problems = check(page, f"{size_name}-scrubber-hover")
    thumb = box(page, ".scrubber-hit")
    page.mouse.move(thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2)
    page.mouse.down()
    page.mouse.move(thumb["x"] + thumb["width"] / 2, track["y"] + track["height"] * 0.4, steps=8)
    problems += check(page, f"{size_name}-scrubber-drag")
    page.mouse.up()
    assert not problems, "\n".join(problems)


@pytest.mark.webkit
@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_text_option_states(browser, server, size_name):
    """选中文字时的选项条和字号菜单。菜单里每一档照自己在屏幕上的大小写，放大白板后几档都很大。"""
    page = mac_window(browser, server.port, MAC_SIZES[size_name])
    problems = []
    page.click('#toolbar [role="radio"][aria-label="文字"]')
    page.mouse.click(300, 300)
    page.wait_for_selector("#ui .text-editor", state="visible")
    page.keyboard.type("牛顿第二定律")
    problems += check(page, f"{size_name}-text-editing")
    # 正在打字时缩放白板（按住 Control 滚动，和触控板捏合一样）：框的字号不变，菜单里的字跟着变大变小
    for name, wheel in (("actual", 0), ("zoomed-in", -600), ("zoomed-out", 1500)):
        if wheel:
            before = page.evaluate("() => __t.scale()")
            page.mouse.move(320, 320)
            page.keyboard.down("Control")
            page.mouse.wheel(0, wheel)
            page.keyboard.up("Control")
            page.wait_for_function("(s) => __t.scale() !== s && __t.viewStill()", arg=before)
        page.click('#props button[aria-label^="字号"]')
        page.wait_for_selector('[role="menu"][aria-label="字号"]')
        problems += check(page, f"{size_name}-text-size-menu-{name}")
        page.keyboard.press("Escape")
        page.wait_for_selector(".menu", state="detached")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_touch_text_option_states(browser, server, size_name):
    """触摸设备上文字框上方的格式条，和它的字号、颜色菜单。"""
    page = new_page(browser, viewport=TOUCH_SIZES[size_name], user_agent=TABLET_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    page.tap('#toolbar [aria-label="文字"]')
    draw(page, [(250, 350), (400, 420), (550, 450)])
    page.wait_for_selector("#ui .text-editor", state="visible")
    page.keyboard.type("牛顿第二定律")
    problems = check(page, f"{size_name}-text-format")
    for name in ("size", "color"):
        page.tap(f"#ui .text-format .tf-{name}")
        page.wait_for_selector("#ui .text-format-menu")
        problems += check(page, f"{size_name}-text-{name}-menu")
        page.tap(f"#ui .text-format .tf-{name}")
    # 答题横线：每条线一个输入框，几行一起选中
    open_paper(open_mac(browser, server.port))
    follow(page)
    page.mouse.click(*window(page, 300, ROWS[1] - 6))
    page.wait_for_selector("#ui .text-line", state="visible")
    page.keyboard.type("牛顿第二定律")
    page.keyboard.press("Enter")
    page.keyboard.type("惯性")
    page.keyboard.press("ControlOrMeta+a")
    problems += check(page, f"{size_name}-text-lines")
    assert not problems, "\n".join(problems)


def lecture_picture(width=640, height=400):
    """讲义上会贴的那种图：白底，几条线和一块深色。"""
    image = Image.new("RGB", (width, height), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, width - 1, height - 1), outline=(120, 120, 130), width=2)
    pen.rectangle((width * 0.08, height * 0.12, width * 0.4, height * 0.5), fill=(40, 60, 90))
    for i in range(6):
        pen.line((width * 0.48, height * (0.15 + i * 0.12), width * 0.92, height * (0.15 + i * 0.12)), (90, 90, 100), 6)
    return encoded(image)


# 闪一下的锁一直留着，好截下来看
HOLD_FLASH = "#ui > .lock-flash { animation: none !important; }"


def write_on(page, picture):
    """图上圈一笔、画一道，图片下面写一行说明（直接放上去：怎么写的由 test_picture_groups.py 测）。"""
    page.evaluate(
        """(id) => {
          const { p: [x0, y0, , x1, y1], grp } = __t.strokeFields(id);
          const at = (u, v) => [x0 + (x1 - x0) * u, y0 + (y1 - y0) * v, 0.5];
          const ring = Array.from({ length: 41 }, (_, i) => at(0.72 + 0.17 * Math.cos(i / 6.2), 0.3 + 0.16 * Math.sin(i / 6.2))).flat();
          const ink = { tool: "pen", color: "#ff3b30", w: 2.4, grp: grp || id };
          __t.addStrokes([
            { id: "ring", ...ink, p: ring },
            { id: "arrow", ...ink, p: [...at(0.64, 0.48), ...at(0.5, 0.62), ...at(0.4, 0.72)] },
            { id: "caption", tool: "text", color: "#1c1c1e", w: 1, fs: 14, aw: 1, x: "图 1：两个特征方向", p: [x0, y1 + 12, 0, x0 + 150, y1 + 40, 0] },
          ]);
          __t.tag([{ id, grp: grp || id }]);
        }""",
        picture,
    )


@pytest.mark.webkit
@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_picture_states(browser, server, size_name):
    """讲义上的图片（docs/backlog/035-paste-image.md）：选中、右键、拖着对齐、拖边、裁剪，和拖文件进来的提示。"""
    from e2e.test_place_pictures import CROP, GUIDES, ITEM, STRIP, doc, drop, middle, placed, where

    page = doc(browser, server)
    w, h = MAC_SIZES[size_name]
    page.set_viewport_size({"width": w, "height": h})
    settle(page)  # 视野跟着窗口调整完再挪，不然落点有时差 10 个像素
    page.evaluate(
        "() => { const [x0, y0, x1] = __t.pageOnScreen(1); const [x, y] = __t.toBoard((x0 + x1) / 2, y0);"
        " __t.lookAt(x, y + 330, 0.9); }"
    )
    tour = Tour(page, size_name)
    settle(page)  # 窗口刚变小，画面还没跟上时放下的位置会偏
    drop(page, lecture_picture(), w / 2, h / 2)
    picture = placed(page)
    page.wait_for_selector("#ui .picture-layer .selection-box", state="attached")
    settle(page)
    tour("picture")
    x0, y0, x1, y1 = where(page, picture)
    cx, cy = middle((x0, y0, x1, y1))
    page.mouse.click(cx, cy, button="right")
    page.wait_for_selector(ITEM.format("裁剪"))
    tour("picture-menu")
    page.keyboard.press("Escape")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 60, cy + 20, steps=4)
    page.mouse.move(w / 2 + 3, cy + 20, steps=4)
    page.wait_for_function("(sel) => document.querySelector(sel).getAttribute('d')", arg=GUIDES)
    tour("picture-aligned")
    page.mouse.up()
    x0, y0, x1, y1 = where(page, picture)
    page.mouse.move(x1, (y0 + y1) / 2)
    page.mouse.down()
    page.mouse.move(x1 - 90, (y0 + y1) / 2, steps=4)
    settle(page)
    tour("picture-edge")
    page.mouse.up()
    page.mouse.dblclick(x0 + 40, y0 + 40)
    page.wait_for_selector(CROP, state="attached")
    tour("picture-crop")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    write_on(page, picture)
    x0, y0, x1, y1 = where(page, picture)
    page.mouse.click(x0 + 30, y0 + 30)
    page.wait_for_selector(f'{STRIP} button[aria-label="取消分组"]')
    settle(page)
    tour("group")
    page.keyboard.down("Shift")
    page.mouse.click(x0 + 30, y1 + 24)
    page.keyboard.up("Shift")
    page.wait_for_selector(f'{STRIP} button[aria-label="分组"]')
    settle(page)
    tour("group-loose")
    page.keyboard.press("Control+g")
    page.wait_for_selector(f'{STRIP} button[aria-label="取消分组"]')
    settle(page)
    tour("group-caption")
    page.mouse.click(x0 + 30, y0 + 30, button="right")
    page.wait_for_selector(ITEM.format("取消分组"))
    tour("group-menu")
    page.keyboard.press("Escape")
    page.add_style_tag(content=HOLD_FLASH)
    page.click(f'{STRIP} button[aria-label="锁定"]')
    page.wait_for_selector(".lock-flash")
    settle(page)
    tour("lock-flash")
    page.mouse.click(x0 + 30, y0 + 30, button="right")
    page.wait_for_selector(ITEM.format("解锁"))
    tour("unlock-menu")
    page.keyboard.press("Escape")
    page.evaluate(
        """() => {
          const data = new DataTransfer();
          data.items.add(new File([new Uint8Array(9)], "图.png", { type: "image/png" }));
          dispatchEvent(new DragEvent("dragover", { dataTransfer: data, bubbles: true, cancelable: true }));
        }"""
    )
    page.wait_for_selector(".drop-zone")
    tour("picture-drop")
    tour.done()


@pytest.mark.webkit
@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_picture_states(browser, server, tmp_path, size_name):
    """iPad 上：长按页面的菜单、选中图片的操作条、更多、裁剪、长按图片。"""
    from e2e.test_picture_groups import GROUP_BAR
    from e2e.test_place_pictures import BAR, CROP, ITEM, doc, middle, placed, where

    doc(browser, server)
    w, h = TOUCH_SIZES[size_name]
    page = new_page(browser, viewport=(w, h), user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    page.wait_for_function("() => __t.sheets().length === 2")
    page.evaluate(
        "() => { const s = __t.sheets()[0]; __t.lookAt(s.x + 297, s.y + 380, Math.min(1.4, innerWidth / 620)); }"
    )
    tour = Tour(page, size_name)
    settle(page)
    finger_hold(page, w * 0.35, h * 0.3, 900)
    page.wait_for_selector(ITEM.format("插入图片…"))
    tour("page-hold-menu")
    file = tmp_path / "图.png"
    file.write_bytes(lecture_picture())
    with page.expect_file_chooser() as chooser:
        page.tap(ITEM.format("插入图片…"))
    chooser.value.set_files(str(file))
    picture = placed(page)
    page.wait_for_selector(BAR, state="visible")
    settle(page)
    tour("picture")
    page.tap(f'{BAR} button:has-text("更多")')
    page.wait_for_selector(ITEM.format("剪切"))
    tour("picture-more")
    page.keyboard.press("Escape")
    page.tap(f'{BAR} button:has-text("裁剪")')
    page.wait_for_selector(CROP, state="attached")
    tour("picture-crop")
    page.tap(f'{BAR} button:has-text("取消")')
    x0, y0, x1, y1 = where(page, picture)
    finger_hold(page, x1 + (w - x1) / 2, h * 0.12, 80)  # 点别处，取消选中
    page.wait_for_selector(BAR, state="hidden")
    finger_hold(page, *middle((x0, y0, x1, y1)), 900)
    page.wait_for_selector(ITEM.format("裁剪"))
    tour("picture-hold-menu")
    page.keyboard.press("Escape")
    write_on(page, picture)
    finger_hold(page, x0 + 30, y0 + 30, 80)
    page.wait_for_selector(BAR, state="visible")
    settle(page)
    tour("group")
    page.tap(f'{BAR} button:has-text("更多")')
    page.wait_for_selector(ITEM.format("取消分组"))
    tour("group-more")
    page.keyboard.press("Escape")
    page.evaluate("(id) => __t.tag([id, 'ring', 'arrow', 'caption'].map((one) => ({ id: one, grp: 'g' })))", picture)
    page.wait_for_selector(GROUP_BAR, state="visible")
    settle(page)
    tour("group-caption")
    page.tap(f'{GROUP_BAR} button:has-text("锁定")')
    page.wait_for_selector(".lock-flash", state="detached")
    finger_hold(page, x0 + 30, y0 + 30, 900)
    page.wait_for_selector(ITEM.format("解锁"))
    tour("unlock-hold-menu")
    tour.done()


# 反馈（docs/backlog/030-feedback-and-logs.md）。状态直接交给页面：这里只看样子，真的提交在 test_feedback_ui.py
LONG_FEEDBACK = "写了大约二十分钟以后笔迹开始断断续续，重新打开白板以后好了一会儿又开始断"
FEEDBACK_STATES = ("sending", "sent", "mac", "network", "login")


def refuse_feedback(waiting):
    """列表是 ``waiting``；提交的都不收，原因是最长的那句。"""

    def answer(route):
        if route.request.method == "GET":
            route.fulfill(json={"items": waiting})
        else:
            route.fulfill(status=429, json={"error": "too-many"})

    return answer


def feedback_refused(page):
    page.click('.feedback-dialog button:text-is("提交")')
    page.wait_for_selector(".feedback-why svg")


def feedback_words(page):
    page.fill(".feedback-words", f"{LONG_FEEDBACK}\n" * 9)
    page.wait_for_function("() => document.querySelector('.feedback-thumb img')?.naturalWidth > 0")


@pytest.mark.parametrize("size_name", list(MAC_SIZES))
def test_mac_feedback_states(browser, make_server, monkeypatch, size_name):
    from e2e.test_feedback_ui import MAC_WINDOW
    from fake_github import CODE
    from whiteboard import capture

    monkeypatch.setattr(capture, "window_png", lambda: MAC_WINDOW)
    page = mac_window(browser, make_server().port, MAC_SIZES[size_name])
    waiting = [
        {"id": f"waiting-{n}", "state": state, "title": title, "source": "mac", "submitted_at": n}
        for n, (state, title) in enumerate([("network", "短的"), ("login", LONG_FEEDBACK * 2), ("sending", "刚交的")])
    ]
    page.route("**/api/feedback?*", refuse_feedback(waiting))
    logins = iter(
        [
            {"status": 503, "json": {"error": "network"}},
            {"status": 503, "json": {"error": "no-gh"}},
            {"json": {"code": CODE, "url": "https://example.com/"}},
        ]
    )
    page.route("**/api/feedback/login?*", lambda route: route.fulfill(**next(logins)))
    page.evaluate("() => { window.open = () => null; }")
    problems = []
    open_gallery(page)
    page.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("设置"))')
    page.locator(".feedback-waiting").first.wait_for()
    # 列表取到数据会重画：找到那一行和滚过去要在同一下里做完，不然滚的是换掉的那一行
    page.evaluate(
        "() => [...document.querySelectorAll('.feedback-waiting')].at(-1).scrollIntoView({ block: 'nearest' })"
    )
    problems += check(page, f"{size_name}-feedback-list")
    page.click('.feedback-waiting button:has-text("登录…")')
    page.wait_for_selector('.feedback-login:has-text("无法连接 GitHub")')
    problems += check(page, f"{size_name}-feedback-login-network")
    page.keyboard.press("Escape")
    page.click('.feedback-waiting button:has-text("登录…")')
    page.wait_for_selector('.feedback-login:has-text("需要安装 GitHub CLI")')
    problems += check(page, f"{size_name}-feedback-login-no-gh")
    page.keyboard.press("Escape")
    page.click('.feedback-waiting button:has-text("登录…")')
    page.wait_for_selector(f'.feedback-login:has-text("{CODE}")')
    problems += check(page, f"{size_name}-feedback-login")
    page.click('.feedback-login button:has-text("拷贝并打开 GitHub")')
    page.wait_for_selector('.feedback-login:has-text("正在等待登录…")')
    problems += check(page, f"{size_name}-feedback-login-wait")
    page.evaluate("() => __t.feedbackLogin(false)")
    page.wait_for_selector('.feedback-login:has-text("登录未完成")')
    problems += check(page, f"{size_name}-feedback-login-ended")
    page.keyboard.press("Escape")
    page.click('.feedback-card button:has-text("提交反馈…")')
    page.wait_for_selector(".feedback-dialog")
    page.wait_for_function("() => document.querySelector('.feedback-thumb img')?.naturalWidth > 0")
    problems += check(page, f"{size_name}-feedback-empty")
    feedback_words(page)
    problems += check(page, f"{size_name}-feedback")
    page.click('button[aria-label="放大屏幕截图"]')
    problems += check(page, f"{size_name}-feedback-screen")
    page.keyboard.press("Escape")
    feedback_refused(page)
    problems += check(page, f"{size_name}-feedback-refused")
    page.click('.feedback-dialog button:has-text("取消")')
    page.keyboard.press("Escape")
    page.wait_for_selector(".gallery", state="detached")
    for state in FEEDBACK_STATES:
        page.evaluate("(state) => __t.feedbackSays(state)", state)
        problems += check(page, f"{size_name}-feedback-says-{state}")
        page.evaluate("() => __t.hush()")
    assert not problems, "\n".join(problems)


@pytest.mark.webkit
@pytest.mark.parametrize("size_name", list(TOUCH_SIZES))
def test_ipad_feedback_states(browser, server, size_name):
    page = new_page(browser, viewport=TOUCH_SIZES[size_name], user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    problems = []
    open_more(page).get_by_role("button", name="提交反馈…").click()
    page.wait_for_function("() => document.querySelector('.feedback-thumb img')?.naturalWidth > 0")
    problems += check(page, f"{size_name}-feedback-empty")
    feedback_words(page)
    page.uncheck('.feedback-dialog input[aria-label="屏幕截图"]')
    problems += check(page, f"{size_name}-feedback")
    page.click('button[aria-label="放大屏幕截图"]')
    problems += check(page, f"{size_name}-feedback-screen")
    page.keyboard.press("Escape")
    page.route("**/api/feedback?*", refuse_feedback([]))
    feedback_refused(page)
    problems += check(page, f"{size_name}-feedback-refused")
    page.click('.feedback-dialog button:has-text("取消")')
    page.wait_for_selector(".feedback-dialog", state="detached")
    for state in FEEDBACK_STATES:
        page.evaluate("(state) => __t.feedbackSays(state)", state)
        problems += check(page, f"{size_name}-feedback-says-{state}")
        page.evaluate("() => __t.hush()")
    go_offline(page)
    open_more(page).locator(".more-row:disabled").wait_for()
    problems += check(page, f"{size_name}-feedback-more-offline")
    assert not problems, "\n".join(problems)
