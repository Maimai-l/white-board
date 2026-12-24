"""菜单、弹出框、面板、确认框、反馈窗口叠在白板上时，按键归谁、点一下算谁的
（whiteboard/web/static/js/overlays.js，docs/backlog/034-decoupling.md 的 9.3、9.4）。

* 接着键盘的 iPad：上面开着东西时，按键不动后面的白板；Esc 一次只关一层，关的是看起来在最上面的那层。
* 长按弹出菜单，松手后马上点其中一项，那一下就算数；松手本身补出来的 click 不能选中什么（033 的 C11）。
"""

from __future__ import annotations

import base64

import pytest

from e2e.more import MORE, open_more
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    MENU,
    TABLET_UA,
    draw,
    enable_pk_picker,
    finger_hold,
    folder_row,
    gallery_with_folder,
    new_page,
    open_gallery,
    open_mac,
    open_pages,
    open_touch,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import drop_pdf, pdf_base64
from e2e.test_feedback_ui import DIALOG as FEEDBACK
from e2e.test_feedback_ui import open_dialog as open_feedback
from e2e.test_locked import damaged
from e2e.test_text import EDITOR, box_on_screen, texts, typed_box
from e2e.test_tool_state import PICKER_TOOL, POP, lit, wait_lit
from whiteboard.store import BoardStore

LOCKED = ".scrim:not(.leaving) .dialog.locked"
ASK = ".scrim:not(.leaving) .dialog.ask"
STATUS = ".panel-status:not(.leaving)"
MORE_PANEL = ".panel-more:not(.leaving)"
PALETTE = ".popover:not(.leaving)"
LARGE = ".feedback-viewer:not(.leaving)"
EXPORT = ".scrim:not(.leaving):not([hidden]) .export-dialog:not(.import-dialog)"
IMPORT = ".scrim:not(.leaving) .import-dialog"
ADJUST = ".export-adjust"
HOLD_MS = 700  # 比长按弹菜单的 500 毫秒长


def middle(page):
    x0, y0, x1, y1 = box_on_screen(page)
    return (x0 + x1) / 2, (y0 + y1) / 2


def item_center(page, label):
    box = page.locator(f"{MENU} .menu-item", has_text=label).bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def ipad_with_text(browser, server):
    """一台 iPad，白板上有一个别的设备打的文字框。"""
    mac, page = open_pages(browser, server.port, picker=True)
    enable_pk_picker(page)
    typed_box(mac, page)
    mac.mouse.click(900, 650)
    page.bring_to_front()
    return page


# ------------------------------------------------------------------- 长按弹出的菜单（C11）


def test_a_tap_right_after_a_long_press_picks_the_item(browser, server):
    """松手后马上点「编辑文字」，点一下就开始编辑，不用等、不用再点一次。"""
    page = ipad_with_text(browser, server)
    where = []
    finger_hold(page, *middle(page), HOLD_MS, during=lambda: where.extend(item_center(page, "编辑文字")))
    page.touchscreen.tap(*where)
    page.wait_for_selector(EDITOR, state="visible", timeout=3000)
    assert page.locator(MENU).count() == 0


# 在文件夹上按住再松手，松手后不补 click（iPad 的 Safari 按得久了就不补，Chromium 的真触摸总会补）
HOLD_FOLDER = """async ([sel, ms]) => {
  const at = __t.center(sel), touch = { pointerType: 'touch', pointerId: 13, pressure: 0, buttons: 0 };
  __t.fire('pointerdown', ...at, touch, document.querySelector(sel));
  await new Promise((done) => setTimeout(done, ms));
  __t.fire('pointerup', ...at, touch, document.querySelector(sel));
}"""


@pytest.mark.webkit
def test_a_tap_right_after_a_long_press_on_a_folder_picks_the_item(browser, server):
    """白板库边栏里长按文件夹弹出的菜单也一样。"""
    page = open_touch(browser, server.port, picker=True)
    name = gallery_with_folder(page, "物理")
    page.evaluate(HOLD_FOLDER, [folder_row(name), HOLD_MS])
    page.touchscreen.tap(*item_center(page, "重命名"))
    page.wait_for_selector('.lib-nav-edit[data-focus-key="folder-edit"]', timeout=3000)


CLICK_ON_LIFT = """(sel) => addEventListener('pointerup', () => setTimeout(() => {
  [...document.querySelectorAll(sel)].find((item) => item.textContent.includes('编辑文字')).click();
  window.clicked = true;
}), { once: true })"""


def test_the_click_of_the_lift_itself_picks_nothing(browser, server):
    """有的浏览器在长按松手后补一下 click，没有新的按下：它落在菜单项上也不算选了它，菜单还开着。"""
    page = ipad_with_text(browser, server)
    page.evaluate(CLICK_ON_LIFT, f"{MENU} .menu-item")
    finger_hold(page, *middle(page), HOLD_MS)
    page.wait_for_function("() => window.clicked")
    assert page.locator(MENU).count() == 1 and not page.locator(EDITOR).is_visible()
    page.touchscreen.tap(*item_center(page, "编辑文字"))
    page.wait_for_selector(EDITOR, state="visible", timeout=3000)


# ------------------------------------------------------------------- 接着键盘的 iPad：按键归最上面那层


def touch_page(browser, server, tablet=False):
    page = new_page(browser, user_agent=TABLET_UA if tablet else IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    if not tablet:
        page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    draw(page, [(300, 420), (360, 440), (420, 420)])
    wait_strokes(page, 1)
    return page


def open_status(page):
    page.click("#status")
    page.wait_for_selector(STATUS)


def open_palette(page):
    page.click('#toolbar button[aria-label="颜色与粗细"]')
    page.wait_for_selector(PALETTE)


def open_question(page):
    open_more(page).get_by_role("button", name="清空白板…").click()
    page.wait_for_selector(ASK)


def open_screenshot(page):
    open_feedback(page)
    page.wait_for_function("() => document.querySelector('.feedback-thumb img')?.naturalWidth > 0")
    page.get_by_role("button", name="放大屏幕截图").click()
    page.wait_for_selector(LARGE)


def open_export(page):
    """「更多」里的「导出…」。"""
    open_more(page).get_by_role("button", name="导出…").click()
    page.wait_for_selector(f"{EXPORT} .export-card")


def open_adjust(page):
    open_export(page)
    page.click('.export-paging button:has-text("调整")')
    page.wait_for_selector(f"{ADJUST} .export-frame")


def open_import(page):
    """白板库里新建白板 → 导入 PDF 或图片…"""
    open_gallery(page)
    page.click(f"{LIBRARY} .lib-new")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="导入 PDF 或图片…").click()
    chooser.value.set_files(
        {"name": "讲义.pdf", "mimeType": "application/pdf", "buffer": base64.b64decode(pdf_base64(3))}
    )
    page.wait_for_selector(f"{IMPORT} .export-card")


def open_size(page):
    page.click(PICKER_TOOL.format("钢笔"))
    page.wait_for_selector(POP)


def open_colour(page):
    page.click('#pk-host [aria-label="更多颜色"]')
    page.wait_for_selector(POP)


LAYERS = {
    "连接": (open_status, STATUS, False),
    "更多": (open_more, MORE_PANEL, True),
    "颜色与粗细": (open_palette, PALETTE, True),
    "确认框": (open_question, ASK, False),
    "反馈": (open_feedback, FEEDBACK, False),
    "放大的截图": (open_screenshot, LARGE, False),
    "导出": (open_export, EXPORT, False),
    "调整页框": (open_adjust, ADJUST, False),
    "导入": (open_import, IMPORT, False),
    "笔具盘的粗细": (open_size, POP, False),
    "笔具盘的颜色": (open_colour, POP, False),
    "笔具盘的更多": (open_more, MORE.split(",")[0], False),
}
# 关掉它之后露出来的那一层，也要再按一次才关
UNDER = {"放大的截图": FEEDBACK, "调整页框": EXPORT}


@pytest.mark.webkit
@pytest.mark.parametrize("name", list(LAYERS))
def test_keys_stay_in_the_layer_on_top(browser, server, name):
    """开着它按 E、⌘Z、⌫、回车，后面的白板和工具都不动；Esc 关掉它之后快捷键照常。"""
    opens, shown, tablet = LAYERS[name]
    page = touch_page(browser, server, tablet)
    before = lit(page)
    opens(page)
    page.evaluate("() => document.activeElement.blur()")  # 焦点不在任何按钮、输入框上
    for key in ("e", "ControlOrMeta+z", "Backspace", "Enter", "Space"):
        if key != "Enter" or name != "导入":  # 导入对话框里回车就是「导入」
            page.keyboard.press(key)
    assert page.locator(shown).count() == 1 and lit(page) == before
    page.keyboard.press("Escape")
    page.wait_for_selector(shown, state="detached")
    if name in UNDER:
        assert page.locator(UNDER[name]).is_visible(), "Esc 一次只关一层"
        page.keyboard.press("Escape")
        page.wait_for_selector(UNDER[name], state="detached")
    page.keyboard.press("m")
    wait_lit(page, "马克笔")
    assert page.evaluate("() => __t.strokeCount()") == 1
    page.keyboard.press("ControlOrMeta+z")
    wait_strokes(page, 0)


def test_keys_stay_in_a_long_press_menu(browser, server):
    """长按文字框弹出菜单：⌫ 不能把后面选中的文字框删掉，E 不换工具，Esc 只关菜单，框还选中着。"""
    page = ipad_with_text(browser, server)
    page.touchscreen.tap(*middle(page))
    selection = page.locator(".text-selection:visible")
    selection.first.wait_for()
    finger_hold(page, *middle(page), HOLD_MS)
    page.wait_for_selector(MENU)
    before = lit(page)
    for key in ("Backspace", "e", "ControlOrMeta+d", "Enter"):
        page.keyboard.press(key)
    assert page.locator(MENU).count() == 1 and lit(page) == before
    page.keyboard.press("Escape")
    page.wait_for_selector(MENU, state="detached")
    assert selection.count() and not page.locator(EDITOR).is_visible()
    page.keyboard.press("m")
    wait_lit(page, "马克笔")
    assert len(texts(page)) == 1


def test_the_board_can_be_zoomed_while_adjusting_the_pages(browser, server):
    """调整页框时白板还看得见、要对着它摆：⌘+、⌘0 照常缩放，按住空格照常拖动画布。"""
    page = touch_page(browser, server)
    open_adjust(page)
    was = page.evaluate("() => __t.scale()")
    page.keyboard.press("ControlOrMeta+=")
    page.wait_for_function("(was) => __t.scale() > was * 1.2", arg=was)
    page.keyboard.press("ControlOrMeta+0")
    page.wait_for_function("() => Math.abs(__t.scale() - 1) < 0.01")
    frames = page.locator(f"{ADJUST} .export-frame").count()
    ink = "() => __t.toWindow(0, 0)"
    before = page.evaluate(ink)
    page.keyboard.down("Space")
    page.mouse.move(700, 700)
    page.mouse.down()
    page.mouse.move(780, 760, steps=4)
    page.mouse.up()
    page.keyboard.up("Space")
    page.wait_for_function(f"(was) => ({ink})()[0] - was[0] > 60", arg=before)  # 松手后还会滑一段
    assert page.locator(f"{ADJUST} .export-frame").count() == frames


def test_escape_while_renaming_keeps_the_old_name_and_the_panel(browser, server):
    """「更多」里改名改到一半按 Esc：名字不变，面板还开着；再按一次才关面板。"""
    page = touch_page(browser, server, tablet=True)
    more = open_more(page)
    was = more.get_by_role("button", name="重命名").inner_text()
    more.get_by_role("button", name="重命名").click()
    page.get_by_role("textbox", name="白板名称").fill("写错了")
    page.keyboard.press("Escape")
    page.wait_for_selector(f"{MORE_PANEL} button[aria-label='重命名'], {MORE_PANEL} .more-name:not(input)")
    assert more.get_by_role("button", name="重命名").inner_text() == was
    page.keyboard.press("Escape")
    page.wait_for_selector(MORE_PANEL, state="detached")


# ------------------------------------------------------------------- 两层叠着


@pytest.fixture
def two_boards(make_server):
    """现在这块是好的，另一块读不全：换到那一块时，每台设备都弹出只读提示。"""
    bad = {}

    def prepare(config):
        store = BoardStore(config.data_dir)
        bad["id"] = store.current_id
        (store.boards_dir / f"{store.current_id}.wbz").write_bytes(damaged(None))
        store.create_board()

    server = make_server(prepare=prepare)
    return server, bad


def lock_prompt(mac, page, bad):
    """另一台设备换到读不全的那块：这台不管上面开着什么，都弹出只读提示。"""
    mac.evaluate("(id) => __t.chooseBoard(id)", bad["id"])
    page.wait_for_selector(LOCKED)


COVERED = """(sel) => {
  const node = document.querySelector(sel), { x, y, width } = node.getBoundingClientRect();
  return !node.contains(document.elementFromPoint(x + width / 2, y + 6));
}"""


@pytest.mark.parametrize(
    "name", ["连接", "更多", "颜色与粗细", "确认框", "反馈", "导入", "笔具盘的粗细", "笔具盘的更多"]
)
def test_escape_closes_one_layer_at_a_time(browser, two_boards, name):
    """上面开着一层时又弹出只读提示：Esc 先关看起来在上面的那个，另一个还在；再按一次关另一个。"""
    server, bad = two_boards
    opens, shown, tablet = LAYERS[name]
    mac = open_mac(browser, server.port)
    page = touch_page(browser, server, tablet)
    opens(page)
    lock_prompt(mac, page, bad)
    both = page.locator(f"{shown}, {LOCKED}")
    assert both.count() == 2, "换白板时有一层自己收起来了，测不出两层叠着"
    # 只读提示后面那层暗处盖不盖得住它：盖住了，看起来在上面的就是提示
    covered = page.evaluate(COVERED, shown)
    page.keyboard.press("e")
    page.keyboard.press("Escape")
    page.wait_for_selector(LOCKED if covered else shown, state="detached")
    assert page.locator(shown if covered else LOCKED).count() == 1
    page.keyboard.press("Escape")
    page.wait_for_selector(shown if covered else LOCKED, state="detached")
    assert "橡皮擦" not in lit(page)


def test_a_tap_on_a_prompt_over_an_open_panel_counts(browser, two_boards):
    """笔具盘的面板开着时弹出只读提示：点一下「保持只读」就关，不用先点一下关掉后面的面板。"""
    server, bad = two_boards
    mac = open_mac(browser, server.port)
    page = touch_page(browser, server)
    open_size(page)
    lock_prompt(mac, page, bad)
    page.locator(LOCKED).get_by_role("button", name="保持只读").tap()
    page.wait_for_selector(LOCKED, state="detached")


@pytest.mark.webkit
def test_page_down_scrolls_the_dialog_after_a_click_in_it(browser, server):
    """点过导出对话框左栏的空处，焦点不在任何按钮上：Page Down 照样滚动缩略图。"""
    mac = open_mac(browser, server.port)
    drop_pdf(mac, "讲义.pdf", 30)
    mac.wait_for_selector(f"{IMPORT} .export-card")
    side = mac.locator(f"{IMPORT} .export-cards")
    box = side.bounding_box()
    mac.mouse.click(box["x"] + 3, box["y"] + 60)
    mac.evaluate("() => document.activeElement.blur()")
    mac.keyboard.press("PageDown")
    mac.wait_for_function("(sel) => document.querySelector(sel).scrollTop > 50", arg=f"{IMPORT} .export-cards")
