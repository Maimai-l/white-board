"""菜单、弹出框、面板、确认框、反馈窗口叠在白板上时，按键归谁、点一下算谁的
（whiteboard/web/static/js/overlays.js，docs/backlog/034-decoupling.md 的 9.3）。

* 接着键盘的 iPad：上面开着东西时，按键不动后面的白板；Esc 一次只关一层，关的是看起来在最上面的那层。
"""

from __future__ import annotations

import pytest

from e2e.more import open_more
from e2e.support import (
    IPAD_UA,
    MENU,
    TABLET_UA,
    draw,
    enable_pk_picker,
    finger_hold,
    new_page,
    open_mac,
    open_pages,
    wait_online,
    wait_strokes,
)
from e2e.test_feedback_ui import DIALOG as FEEDBACK
from e2e.test_feedback_ui import open_dialog as open_feedback
from e2e.test_locked import damaged
from e2e.test_text import EDITOR, box_on_screen, texts, typed_box
from e2e.test_tool_state import lit, wait_lit
from whiteboard.store import BoardStore

LOCKED = ".scrim:not(.leaving) .dialog.locked"
ASK = ".scrim:not(.leaving) .dialog.ask"
STATUS = ".panel-status:not(.leaving)"
MORE_PANEL = ".panel-more:not(.leaving)"
PALETTE = ".popover:not(.leaving)"
LARGE = ".feedback-viewer:not(.leaving)"
HOLD_MS = 700  # 比长按弹菜单的 500 毫秒长


def middle(page):
    x0, y0, x1, y1 = box_on_screen(page)
    return (x0 + x1) / 2, (y0 + y1) / 2


def ipad_with_text(browser, server):
    """一台 iPad，白板上有一个别的设备打的文字框。"""
    mac, page = open_pages(browser, server.port, picker=True)
    enable_pk_picker(page)
    typed_box(mac, page)
    mac.mouse.click(900, 650)
    page.bring_to_front()
    return page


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


LAYERS = {
    "连接": (open_status, STATUS, False),
    "更多": (open_more, MORE_PANEL, True),
    "颜色与粗细": (open_palette, PALETTE, True),
    "确认框": (open_question, ASK, False),
    "反馈": (open_feedback, FEEDBACK, False),
    "放大的截图": (open_screenshot, LARGE, False),
}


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
        page.keyboard.press(key)
    assert page.locator(shown).count() == 1 and lit(page) == before
    page.keyboard.press("Escape")
    page.wait_for_selector(shown, state="detached")
    if name == "放大的截图":
        assert page.locator(FEEDBACK).is_visible(), "Esc 只关放大的图"
        page.keyboard.press("Escape")
        page.wait_for_selector(FEEDBACK, state="detached")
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


@pytest.mark.parametrize("name", ["连接", "更多", "颜色与粗细", "确认框", "反馈"])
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
