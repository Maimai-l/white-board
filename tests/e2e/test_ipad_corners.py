"""iPad 顶上：左上角一条（返回、白板名、连接图标），别的都在「更多」里，笔具盘浮在最上面
（docs/backlog/036-ipad-corners.md 的验收，一条一个用例）。
"""

from __future__ import annotations

import pytest

from e2e.more import MORE, close_more, more_items, more_switch, open_more
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    PICKER,
    TABLET_UA,
    drag,
    draw,
    enable_pk_picker,
    finger_tap,
    new_board,
    new_page,
    open_mac,
    open_touch,
    serve_with_perms,
    settled_center,
    triple_tap_status,
    view,
    wait_online,
    wait_still,
    wait_strokes,
)
from e2e.test_doc_pages import DOC, SOURCES, drop_pdf, page_point, wait_doc

BACK = 'button[aria-label="白板库"]'
CIRCLE = "() => document.querySelector('#pk-host .pk-picker').dataset.state === 'minimized'"
DOCKED = "() => document.querySelector('#pk-host .pk-picker').dataset.state === 'docked'"
LANDSCAPE, PORTRAIT, MINI = (1180, 820), (820, 1180), (1133, 744)

# 左上角一条里各样东西的位置（页面坐标）。图标量画出来的图形，名字量字本身
CORNER = """() => {
  const bar = document.querySelector('[role="group"][aria-label="白板"]');
  const rect = (r) => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height });
  const back = bar.querySelector('button[aria-label="白板库"] svg');
  const link = bar.querySelector('#status svg');
  const walker = document.createTreeWalker(bar, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  range.selectNodeContents(walker.nextNode());
  return {
    bar: rect(bar.getBoundingClientRect()),
    back: back && rect(back.getBoundingClientRect()),
    link: rect(link.getBoundingClientRect()),
    name: rect(range.getBoundingClientRect()),
    text: range.toString(),
    color: getComputedStyle(link).stroke,
  };
}"""

# 窗口里这一点点下去点到的是谁
HIT = """([x, y]) => {
  const node = document.elementFromPoint(x, y);
  if (node.closest('#pk-host .pk-picker')) return 'picker';
  if (node.closest('.panel')) return 'panel';
  const button = node.closest('button');
  return button ? button.getAttribute('aria-label') : node.id || node.className;
}"""


# 每点一下按钮，当场（这一下点按处理完时）新开了几条连接：window.triesPerTap
COUNT_TRIES = """() => {
  let opened = 0;
  let before = 0;
  window.triesPerTap = [];
  window.WebSocket = class extends WebSocket {
    constructor(...args) {
      super(...args);
      opened += 1;
    }
  };
  addEventListener('click', () => { before = opened; }, true);
  addEventListener('click', () => window.triesPerTap.push(opened - before));
}"""


def corner(page):
    return page.evaluate(CORNER)


def box(page, selector):
    return page.locator(selector).bounding_box()


def open_ipad(browser, port, size=LANDSCAPE, **options):
    page = new_page(browser, viewport=size, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    enable_pk_picker(page)
    return page


def move_picker(page, where):
    """把笔具盘拖到一条边（top、left…）或者一个角（tl、br…）。收成圆时先点开。"""
    width, height = page.viewport_size["width"], page.viewport_size["height"]
    if page.evaluate(CIRCLE):
        circle = box(page, PICKER)
        page.mouse.click(circle["x"] + circle["width"] / 2, circle["y"] + circle["height"] / 2)
        page.wait_for_function(DOCKED)
    x0, y0 = settled_center(page)
    spots = {
        "top": (width / 2, 30), "bottom": (width / 2, height - 30),
        "left": (30, height / 2), "right": (width - 30, height / 2),
        "tl": (40, 40), "tr": (width - 40, 40), "bl": (40, height - 40), "br": (width - 40, height - 40),
    }  # fmt: skip
    drag(page, x0, y0, *spots[where])
    page.wait_for_function(CIRCLE if len(where) == 2 else DOCKED)
    if len(where) > 2:
        page.wait_for_function(
            "(edge) => document.querySelector('#pk-host .pk-picker').dataset.dock === edge", arg=where
        )
    page.mouse.move(width / 2, height / 2)
    wait_still(page)


def rename(page, name):
    page.evaluate("(name) => whiteboard.net.send({ t: 'rename', board: whiteboard.state.id, name })", name)
    page.wait_for_function("(name) => (whiteboard.state.meta.name || '') === name", arg=name)


def open_document(browser, server, pages=2):
    """Mac 上导入一份 PDF，iPad 跟着换到这块文档板。"""
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", pages)
    if pages > 1:
        mac.wait_for_selector(".import-dialog")
        mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    ipad = open_ipad(browser, server.port)
    ipad.wait_for_function(f"() => !!({DOC})()")
    return mac, ipad


# ------------------------------------------------------------ 左上角一条


@pytest.mark.webkit
@pytest.mark.parametrize("size", [LANDSCAPE, PORTRAIT], ids=["landscape", "portrait"])
def test_the_corner_never_moves_wherever_the_picker_is(browser, server, size):
    """验收 1：笔具盘停在四条边、收到四个角，左上角一条的位置和大小都不变，白板内容也不挪。"""
    ipad = open_ipad(browser, server.port, size)
    before, content = corner(ipad), view(ipad)
    assert (before["bar"]["left"], before["bar"]["top"], before["bar"]["height"]) == (20, 20, 44)
    assert ipad.locator("#topright").count() == 0  # 右上角什么都没有
    for where in ("top", "tl", "left", "bl", "bottom", "br", "right", "tr"):
        move_picker(ipad, where)
        assert corner(ipad) == before, where
        assert view(ipad) == content, where


@pytest.mark.webkit
@pytest.mark.parametrize("size", [LANDSCAPE, PORTRAIT], ids=["landscape", "portrait"])
def test_docked_at_the_top_the_picker_sits_at_the_edge_and_takes_the_taps(browser, server, size):
    """验收 2：停在顶部时上沿离屏幕边 20，和停在底部一样大；盖住左上角的地方点到的是笔具盘。"""
    ipad = open_ipad(browser, server.port, size)
    rename(ipad, "线性代数 第四章 特征值与特征向量")
    wait_still(ipad)
    low = box(ipad, PICKER)
    move_picker(ipad, "top")
    high = box(ipad, PICKER)
    assert abs(high["y"] - 20) < 0.5
    assert (round(high["width"]), round(high["height"])) == (round(low["width"]), round(low["height"]))
    assert abs(high["x"] + high["width"] / 2 - size[0] / 2) < 0.5

    bar = corner(ipad)["bar"]
    assert high["x"] < bar["right"]  # 确实叠上了
    y = bar["top"] + bar["height"] / 2
    # 笔具盘的两端是半圆：从它的外框里面 12 开始才算叠上
    for x in range(round(high["x"]) + 12, round(bar["right"]), 6):
        assert ipad.evaluate(HIT, [x, y]) == "picker", x
    assert ipad.evaluate(HIT, [bar["left"] + 22, y]) == "白板库"  # 没盖住的返回照样点得到
    # 点叠着的地方：不会误开白板库和连接面板
    ipad.touchscreen.tap(bar["right"] - 20, y)
    ipad.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")
    assert ipad.locator(LIBRARY).count() == 0
    assert ipad.locator(".panel").count() == 0


@pytest.mark.webkit
def test_collapsed_onto_the_corner_a_tap_opens_the_picker_and_the_next_goes_back(browser, server):
    """验收 3：笔具盘收到左上角，盖住返回；点圆先展开，再点返回就回白板库。"""
    ipad = open_ipad(browser, server.port)
    move_picker(ipad, "tl")
    circle = box(ipad, PICKER)
    assert (round(circle["x"]), round(circle["y"])) == (20, 20)
    back = corner(ipad)["back"]
    x, y = back["left"] + back["width"] / 2, back["top"] + back["height"] / 2
    ipad.touchscreen.tap(x, y)
    ipad.wait_for_function(DOCKED)
    wait_still(ipad)
    assert ipad.locator(LIBRARY).count() == 0
    ipad.touchscreen.tap(x, y)
    ipad.wait_for_selector(LIBRARY)


def test_the_circle_only_opens_when_the_pencil_is_right_over_it(browser, server):
    """收在左上角时 Pencil 去点旁边的连接图标：指到圆上才展开，旁边不展开。"""
    ipad = open_ipad(browser, server.port)
    move_picker(ipad, "tl")
    link = box(ipad, "#status")
    circle = box(ipad, PICKER)
    x, y = link["x"] + 2, link["y"] + link["height"] / 2  # 按钮靠圆的那一边，以前离圆 56 点就展开
    assert x < circle["x"] + circle["width"] + 56
    assert x > circle["x"] + circle["width"]
    ipad.mouse.move(700, 500)  # 先离开过圆，再靠近才算数
    ipad.mouse.move(x, y)
    assert ipad.evaluate(CIRCLE)
    ipad.mouse.click(x, y)
    ipad.wait_for_selector(".panel-status")
    assert ipad.evaluate(CIRCLE)
    ipad.keyboard.press("Escape")
    ipad.mouse.move(circle["x"] + circle["width"] / 2, circle["y"] + circle["height"] / 2)
    ipad.wait_for_function(DOCKED)


@pytest.mark.webkit
@pytest.mark.parametrize("size", [LANDSCAPE, MINI], ids=["ipad", "mini"])
def test_the_connection_panel_opens_over_the_picker_docked_on_the_left(browser, server, size):
    """验收 4：笔具盘停在左边，点连接图标：面板开在图标下面、盖在笔具盘上，里面每一样都点得到。"""
    open_mac(browser, server.port)
    ipad = open_ipad(browser, server.port, size)
    move_picker(ipad, "left")
    link = corner(ipad)["link"]
    x, y = link["left"] + link["width"] / 2, link["top"] + link["height"] / 2
    ipad.touchscreen.tap(x, y)
    ipad.wait_for_selector(".panel-status")
    wait_still(ipad, ".panel-status")
    panel, picker = box(ipad, ".panel-status"), box(ipad, PICKER)
    assert abs(panel["y"] - (20 + 44 + 8)) < 0.5
    assert panel["x"] <= link["left"] and link["right"] <= panel["x"] + panel["width"]
    assert panel["x"] < picker["x"] + picker["width"] and picker["y"] < panel["y"] + panel["height"]  # 叠着
    go = ipad.get_by_role("button", name="正在看的地方")
    assert go.count() == 1
    for spot in (go.bounding_box(), box(ipad, ".panel-status .device-name")):
        assert ipad.evaluate(HIT, [spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2]) != "picker"
    go.tap()
    ipad.wait_for_selector(".panel-status", state="detached")


@pytest.mark.parametrize("size", [LANDSCAPE, PORTRAIT, MINI, (507, 820), (320, 820)], ids=str)
def test_many_devices_scroll_above_the_picker(browser, server, size):
    """设备很多：面板在笔具盘上面就停住，在里面滚到最后一台，笔具盘每一样都点得到。"""
    ipad = open_ipad(browser, server.port, size)
    ipad.tap("#status")
    ipad.wait_for_selector(".panel-status")
    ipad.evaluate(
        "(list) => { __t.devicesSeen(list); __t.hush(); }", [{"label": f"第 {n} 台 iPad"} for n in range(1, 31)]
    )
    ipad.wait_for_selector('.panel-status :text("第 30 台 iPad")')
    wait_still(ipad, ".panel-status")
    panel, picker = box(ipad, ".panel-status"), box(ipad, PICKER)
    beside = panel["x"] + panel["width"] < picker["x"]  # 横着拿时笔具盘在面板右边，互相碰不到
    assert beside or picker["y"] - 12 <= panel["y"] + panel["height"] <= picker["y"] - 4
    last = ipad.locator('.panel-status :text("第 30 台 iPad")')
    last.scroll_into_view_if_needed()
    shape = last.bounding_box()
    spot = [shape["x"] + 4, shape["y"] + shape["height"] / 2]
    assert ipad.evaluate(HIT, spot) == "panel"
    for tool in ("pen", "marker", "eraser", "lasso"):
        ipad.click(f'#pk-host [data-tool="{tool}"]', trial=True)


@pytest.mark.parametrize("where", ["bottom", "left", "top", "tl"])
@pytest.mark.parametrize("size", [LANDSCAPE, PORTRAIT, (507, 820)], ids=str)
def test_the_recorder_is_never_under_the_picker(browser, server, size, where):
    """诊断面板开着时，不管笔具盘停在哪一边，录制条都露在外面、点得到。"""
    ipad = open_ipad(browser, server.port, size)
    triple_tap_status(ipad)
    ipad.wait_for_selector("#rec:not([hidden])")
    ipad.wait_for_selector(".panel-status")  # 点三下也打开了连接面板：同样不能盖住它
    wait_still(ipad, ".panel-status")
    if where != "bottom":  # 笔具盘一动，面板自己收起
        ipad.evaluate("(w) => (w === 'tl' ? __t.minimizePicker(w) : __t.dockPicker(w))", where)
        ipad.wait_for_function(CIRCLE if where == "tl" else DOCKED)
        wait_still(ipad)
    for button in ipad.locator("#rec button:visible").all():
        shape = button.bounding_box()
        for x in (shape["x"] + 3, shape["x"] + shape["width"] / 2, shape["x"] + shape["width"] - 3):
            assert ipad.evaluate(HIT, [x, shape["y"] + shape["height"] / 2]) not in ("picker", "panel"), (
                button.inner_text()
            )
    ipad.click("#rec button:visible >> nth=0")
    ipad.wait_for_selector('#rec button:has-text("停止录制")')


NAMES = [
    "", "a", "我", "特征值", "Math", "线性代数", "Linear Algebra", "线性代数 第四章",
    "线性代数 第四章 特征值与特征向量", "iiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiii",
    "Notes on the Fundamental Theorem of Linear Algebra, part two", "数" * 60,
]  # fmt: skip


@pytest.mark.webkit
def test_the_corner_stays_balanced_whatever_the_name(browser, server):
    """验收 5：名字从 1 个字到 60 个字，左右一样宽，名字到两个图标的空当相差不到 1；截断时量到省略号。"""
    ipad = open_ipad(browser, server.port)
    for name in NAMES:
        rename(ipad, name)
        now = corner(ipad)
        ends = (now["back"]["left"] - now["bar"]["left"], now["bar"]["right"] - now["link"]["right"])
        assert abs(ends[0] - 15) < 0.6 and abs(ends[1] - 15) < 0.6, (name, ends)
        gaps = (now["name"]["left"] - now["back"]["right"], now["link"]["left"] - now["name"]["right"])
        assert abs(gaps[0] - gaps[1]) <= 1, (name, gaps)
        assert gaps[0] >= 20.5, (name, gaps)
        assert 156 <= now["bar"]["width"] <= 319.5, (name, now["bar"]["width"])
        assert now["back"]["height"] == now["link"]["height"]
        shown = now["text"]
        if shown.endswith("…"):
            assert name.startswith(shown[:-1])
            assert now["bar"]["width"] > 319 - 24, (name, now["bar"]["width"])  # 截到放得下的最后一个字
        else:
            assert shown == (name or "白板")
    assert corner(ipad)["text"].endswith("…")


def test_the_corner_fits_a_narrow_split_view(browser, server):
    """分屏很窄（320）：左右各留 20，名字截断，「更多」也不出屏幕。"""
    ipad = open_ipad(browser, server.port, (320, 820))
    rename(ipad, "线性代数 第四章 特征值与特征向量")
    bar = corner(ipad)["bar"]
    assert bar["left"] == 20 and bar["right"] <= 300
    open_more(ipad)
    wait_still(ipad, "#pk-host .pk-pop")
    more = box(ipad, "#pk-host .pk-pop")
    assert more["x"] >= 0 and more["x"] + more["width"] <= 320 and more["y"] >= 0


# ------------------------------------------------------------ 连接


@pytest.mark.webkit
def test_losing_the_mac_turns_the_icon_gray_and_offers_a_retry(browser, server, make_gate):
    """验收 6：断开之后图标变灰、这一条的大小不变，点开有重试；恢复后变蓝。"""
    gate = make_gate(server.port)
    ipad = open_ipad(browser, gate.port)
    before = corner(ipad)
    assert before["color"] == "rgb(0, 122, 255)"
    gate.refuse()
    ipad.wait_for_selector('button[aria-label="未连接"]', timeout=20000)
    after = corner(ipad)
    assert after["color"] == "rgb(142, 142, 147)"
    assert after["bar"] == before["bar"]
    ipad.tap('button[aria-label="未连接"]')
    panel = ipad.locator(".panel-status")
    wait_still(ipad, ".panel-status")
    retry = panel.get_by_role("button", name="重试").bounding_box()
    assert panel.get_by_role("button", name="前往").count() == 0
    # 点下去当场就连一次，不等页面自己隔几秒的那一次
    ipad.evaluate(COUNT_TRIES)
    ipad.touchscreen.tap(retry["x"] + retry["width"] / 2, retry["y"] + retry["height"] / 2)
    ipad.wait_for_function("() => window.triesPerTap.length === 1")
    assert ipad.evaluate("() => window.triesPerTap") == [1]
    gate.restore()
    # 按位置点：页面自己也在重连，先连上的话重试已经没有了
    ipad.touchscreen.tap(retry["x"] + retry["width"] / 2, retry["y"] + retry["height"] / 2)
    wait_online(ipad, timeout=12000)
    assert corner(ipad) == before
    ipad.wait_for_function("() => !document.querySelector('.panel-status').innerText.includes('重试')")


def test_the_connection_panel_only_has_the_connection(browser, server):
    """点开是连着的 Mac 和别的设备在第几页，没有「已连接」这样的字，也没有别的设置。"""
    mac = open_mac(browser, server.port)
    draw(mac, [(300, 300), (420, 360)], pointer_type="mouse")
    tablet = open_touch(browser, server.port)
    ipad = open_ipad(browser, server.port)
    ipad.wait_for_function("() => whiteboard.ui.devices.length === 2")
    ipad.tap("#status")
    panel = ipad.locator(".panel-status")
    panel.wait_for()
    host = ipad.evaluate("() => whiteboard.ui.info.hostname").removesuffix(".local")
    names = panel.locator(".device-name").all_inner_texts()
    assert names[0] == host and len(names) == 2
    # 「前往」等那台设备报了自己在看哪里才有
    ipad.wait_for_function("() => document.querySelectorAll('.panel-status .device-row button').length === 2")
    assert panel.locator("button").all_inner_texts() == ["前往", "前往"]
    assert "已连接" not in panel.inner_text()
    # 设备走了，开着的面板跟着少一行
    tablet.context.close()
    ipad.wait_for_function("() => document.querySelectorAll('.panel-status .device-name').length === 1")


def test_panels_close_when_the_ipad_turns_or_the_picker_leaves(browser, server):
    """面板开着时转屏、拖走笔具盘，面板关掉；同一时间只有一个面板。"""
    ipad = open_ipad(browser, server.port)
    ipad.tap("#status")
    ipad.wait_for_selector(".panel-status")
    ipad.set_viewport_size({"width": 820, "height": 1180})
    ipad.wait_for_selector(".panel-status", state="detached")

    open_more(ipad)
    ipad.set_viewport_size({"width": 1180, "height": 820})
    ipad.wait_for_selector(MORE, state="detached")

    open_more(ipad)
    x, y = settled_center(ipad)
    drag(ipad, x, y, 590, 40)
    ipad.wait_for_selector(MORE, state="detached")
    wait_still(ipad)

    ipad.tap("#status")
    ipad.wait_for_selector(".panel-status")
    open_more(ipad)
    ipad.wait_for_selector(".panel-status", state="detached")


# ------------------------------------------------------------ 更多


@pytest.mark.webkit
def test_more_has_the_name_export_background_and_the_switches(browser, server):
    """验收 7：文档板的「更多」从上到下是哪些；大白板没有插入空白页和页码滑条。"""
    _mac, ipad = open_document(browser, server)
    assert more_items(ipad) == [
        "讲义", "导出…", "在这一页后面插入空白页", "空白页的背景",
        "用手指绘图", "形状识别", "文字工具", "页码滑条", "自动最小化",
        "提交反馈…", "拷贝最近的日志", "清空白板…",
    ]  # fmt: skip
    open_more(ipad).get_by_text("在这一页后面插入空白页").tap()
    ipad.wait_for_function(f"() => ({SOURCES})().includes(null)")
    ipad.wait_for_selector(MORE, state="detached")
    # 页码滑条按这块白板有没有页来出现
    assert ipad.evaluate("() => !document.querySelector('.scrubber').hidden")


@pytest.mark.webkit
def test_more_renames_exports_and_changes_the_background(browser, server):
    """验收 7：在「更多」里改名、换背景、导出；左上角的名字跟着变。"""
    mac = open_mac(browser, server.port)
    ipad = open_ipad(browser, server.port)
    items = more_items(ipad)
    assert "背景" in items and "在这一页后面插入空白页" not in items and "页码滑条" not in items

    more = open_more(ipad)
    more.get_by_role("button", name="重命名").tap()
    field = ipad.get_by_role("textbox", name="白板名称")
    field.fill("线性代数")
    field.press("Enter")
    ipad.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '线性代数'")
    assert more.get_by_role("button", name="重命名").inner_text() == "线性代数"
    mac.wait_for_function("() => document.querySelector('.topbar-name').textContent === '线性代数'")

    more.get_by_role("radio", name="点阵").tap()
    mac.wait_for_function("() => whiteboard.state.meta.background.pattern === 'dots'")
    ipad.wait_for_function(
        "() => document.querySelector('.more [role=\"radio\"][title=\"点阵\"]').getAttribute('aria-checked') === 'true'"
    )
    more.get_by_text("导出…").tap()
    ipad.wait_for_selector(".export-dialog")
    ipad.wait_for_selector(MORE, state="detached")


@pytest.mark.webkit
def test_renaming_can_be_given_up_and_survives_a_tap_outside(browser, server):
    """改名时按 Esc 放弃；写到一半点白板，名字照样改掉，「更多」关上。"""
    ipad = open_ipad(browser, server.port)
    rename(ipad, "旧名字")
    open_more(ipad).get_by_role("button", name="重命名").tap()
    field = ipad.get_by_role("textbox", name="白板名称")
    assert field.input_value() == "旧名字"
    field.fill("不要这个")
    field.press("Escape")
    ipad.wait_for_selector(f"{MORE.split(',')[0]} .more-name .more-label:text-is('旧名字')")
    assert corner(ipad)["text"] == "旧名字"

    ipad.get_by_role("button", name="重命名").tap()
    ipad.get_by_role("textbox", name="白板名称").fill("新名字")
    ipad.touchscreen.tap(500, 200)
    ipad.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '新名字'")
    ipad.wait_for_selector(MORE, state="detached")


def test_a_change_from_another_device_does_not_interrupt_renaming(browser, server):
    """正在改名时别的设备换了背景：输入框还在、写的字还在。"""
    mac = open_mac(browser, server.port)
    ipad = open_ipad(browser, server.port)
    open_more(ipad).get_by_role("button", name="重命名").tap()
    field = ipad.get_by_role("textbox", name="白板名称")
    field.press_sequentially("写到一")
    mac.click('#topbar button[aria-label="白板设置"]')
    mac.click('.panel-settings .bg-opt[title="横线"]')
    ipad.wait_for_function("() => whiteboard.state.meta.background.pattern === 'lines'")
    field.press_sequentially("半")
    field.press("Enter")
    ipad.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '写到一半'")


def test_a_name_half_typed_is_dropped_when_the_mac_changes_boards(browser, server):
    """正在改名时 Mac 换了白板：输入框收掉，写到一半的名字两块上都没有。"""
    mac = open_mac(browser, server.port)
    ipad = open_ipad(browser, server.port)
    rename(ipad, "原来的")
    open_more(ipad).get_by_role("button", name="重命名").tap()
    field = ipad.get_by_role("textbox", name="白板名称")
    field.press_sequentially("写到一半")
    new = new_board(mac)
    ipad.wait_for_function("(id) => __t.board().id === id", arg=new)
    field.wait_for(state="detached")
    ipad.keyboard.press("Enter")
    rename(mac, "新的这块")  # 排在后面的名字到了，前面要是发过也到了
    ipad.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '新的这块'")
    assert sorted(one["name"] for one in ipad.evaluate("() => __t.boards()")) == ["原来的", "新的这块"]


def test_the_switches_in_more_work_and_are_remembered(browser, server):
    """几个开关拨了就生效，关上再开、重新载入之后还是那样。"""
    ipad = open_ipad(browser, server.port)
    states = {name: more_switch(ipad, name).is_checked() for name in ("用手指绘图", "形状识别", "文字工具")}
    for name, on in states.items():
        more_switch(ipad, name).tap()
        assert more_switch(ipad, name).is_checked() is not on
    close_more(ipad)
    ipad.reload()
    wait_online(ipad)
    enable_pk_picker(ipad)
    for name, on in states.items():
        assert more_switch(ipad, name).is_checked() is not on, name

    more_switch(ipad, "自动最小化").tap()
    close_more(ipad)
    draw(ipad, [(300, 300), (420, 360)])
    wait_strokes(ipad, 1)
    ipad.wait_for_function(CIRCLE)


@pytest.mark.webkit
def test_a_device_without_permissions_only_sees_its_own_switches(browser, server):
    """验收 8：默认权限的设备没有返回；「更多」里没有改名、导出、背景、清空。"""
    ipad = open_ipad(browser, server.port)
    serve_with_perms(ipad, "")
    enable_pk_picker(ipad)
    assert ipad.locator(BACK).count() == 0
    now = corner(ipad)
    assert now["back"] is None and now["text"] == "白板"
    assert abs(now["name"]["left"] - now["bar"]["left"] - 16) < 0.6
    assert abs(now["link"]["left"] - now["name"]["right"] - 21) < 1
    assert more_items(ipad) == ["用手指绘图", "形状识别", "文字工具", "自动最小化", "提交反馈…", "拷贝最近的日志"]
    assert open_more(ipad).locator(".more-rule").count() == 1  # 只剩两组，中间一条分隔线
    # 名字很长时也不超过 319
    close_more(ipad)
    rename(ipad, "数" * 60)
    now = corner(ipad)
    assert now["bar"]["width"] <= 319.5 and now["text"].endswith("…")


@pytest.mark.webkit
def test_a_device_without_the_picker_has_the_same_more(browser, server):
    """验收 9：没有笔具盘的设备，普通工具栏的「更多」里也有改名、导出和背景。"""
    mac = open_mac(browser, server.port)
    tablet = new_page(browser, viewport=LANDSCAPE, user_agent=TABLET_UA, touch=True)
    tablet.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(tablet)
    assert corner(tablet)["bar"]["left"] == 20
    assert more_items(tablet) == [
        "白板",
        "导出…",
        "回到内容",
        "背景",
        "用手指绘图",
        "形状识别",
        "文字工具",
        "提交反馈…",
        "拷贝最近的日志",
        "清空白板…",
    ]
    more = open_more(tablet)
    wait_still(tablet, ".panel-more")
    panel, bar = box(tablet, ".panel-more"), box(tablet, "#toolbar")
    assert panel["y"] >= 0 and panel["y"] + panel["height"] <= bar["y"]
    more.get_by_role("radio", name="横线").tap()
    mac.wait_for_function("() => whiteboard.state.meta.background.pattern === 'lines'")
    more.get_by_role("button", name="重命名").tap()
    field = tablet.get_by_role("textbox", name="白板名称")
    field.fill("平板改的")
    field.press("Enter")
    tablet.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '平板改的'")
    more.get_by_text("导出…").tap()
    tablet.wait_for_selector(".export-dialog")


def test_the_keyboard_does_not_close_the_name_field_on_other_tablets(browser, server):
    """没有笔具盘的平板上改名：屏幕键盘弹出来，窗口矮了一截，输入框还在、露在外面，接着打完名字照样改掉。"""
    tablet = open_touch(browser, server.port)
    open_more(tablet).get_by_role("button", name="重命名").tap()
    field = tablet.get_by_role("textbox", name="白板名称")
    field.press_sequentially("键盘弹")
    tablet.set_viewport_size({"width": LANDSCAPE[0], "height": 480})
    tablet.wait_for_function("""() => {
      const [name, bar] = ['input[aria-label="白板名称"]', '#toolbar'].map((one) => document.querySelector(one)?.getBoundingClientRect());
      return innerHeight === 480 && name && name.top >= 0 && name.bottom <= bar.top && bar.bottom <= innerHeight;
    }""")
    tablet.keyboard.type("出来了")
    tablet.keyboard.press("Enter")
    tablet.wait_for_function("() => document.querySelector('#topleft').innerText.trim() === '键盘弹出来了'")


def test_a_picker_that_fails_to_load_leaves_the_same_entries(browser, server):
    """笔具盘没载入：换成普通工具栏，「更多」照样有导出和背景。"""
    ipad = new_page(browser, viewport=LANDSCAPE, user_agent=IPAD_UA, touch=True)
    ipad.route("**/pencilkit-picker.js", lambda route: route.abort())
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    ipad.wait_for_selector("text=无法载入笔具盘")
    items = more_items(ipad)
    assert "导出…" in items and "背景" in items and "自动最小化" not in items


def test_inserting_a_page_uses_the_page_in_view(browser, server):
    """「更多」里插入的空白页加在屏幕中间那一页后面。"""
    mac, ipad = open_document(browser, server, pages=3)
    page_point(ipad, 1)
    open_more(ipad).get_by_text("在这一页后面插入空白页").tap()
    mac.wait_for_function(f"() => JSON.stringify(({SOURCES})()) === '[0,1,null,2]'")
