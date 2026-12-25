"""盖着东西时按键不能改到后面，别的设备在动的时候手上的事不能丢（2026-12-22 审校 1.3.0 时发现）。

* 白板库、确认框盖着白板：快捷键不能动后面看不见的笔迹和白板。
* 改白板名改到一半，别的设备动了名单：打了的字还在，输入法选词不被打断。
* 别的设备正在编辑的文字框：圈在一起也不能挪、不能删。
"""

from __future__ import annotations

import pytest

from e2e.support import LIBRARY, gone, open_gallery, open_mac, open_pages, open_touch, wait_strokes
from e2e.test_doc_pages import SOURCES, drop_pdf, wait_doc
from e2e.test_feedback_ui import DIALOG as FEEDBACK
from e2e.test_feedback_ui import open_dialog
from e2e.test_mac_library import PANEL, card, go, library, open_at, row, seeded
from e2e.test_mac_select import EDITOR, FIRST, ON_FIRST, OUTLINE, STRIP, TOOL, mouse_path, note, text_box, two_strokes

ASK = ".scrim:not(.leaving) .dialog.ask"
SHOWN = f"() => [...document.querySelectorAll('{LIBRARY} main [data-board] .board-name')].map((n) => n.textContent)"
NAME = f'{LIBRARY} input[aria-label="白板名称"]'
SETTLED = "() => whiteboard.net.outbox.length === 0"


def names(page):
    return page.evaluate(SHOWN)


def ask_to_delete_folder(page, folder="物理"):
    page.click(row(folder), button="right")
    page.click('.menu-item:has-text("删除文件夹")')
    page.wait_for_selector(ASK)


# ------------------------------------------------------------------- 白板库盖着白板


def test_undo_in_the_library_leaves_the_ink_behind_it_alone(browser, make_server):
    """在白板库里把一块移到回收站，顺手按 ⌘Z：后面白板上刚写的那一笔不能少。"""
    mac = open_at(browser, make_server(prepare=seeded()))
    mouse_path(mac, FIRST)
    wait_strokes(mac, 1)
    open_gallery(mac)
    go(mac, "全部白板")
    mac.click(card("期中复习提纲"))
    mac.keyboard.press("ControlOrMeta+Backspace")
    mac.wait_for_selector(card("期中复习提纲"), state="detached")
    mac.keyboard.press("ControlOrMeta+z")
    mac.keyboard.press("p")
    mac.wait_for_function(SETTLED)
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 1
    assert mac.is_visible(LIBRARY)


def test_delete_in_the_library_does_not_delete_the_ink_selected_behind_it(browser, server):
    mac, other = two_strokes(browser, server)
    mac.mouse.click(*ON_FIRST)
    mac.wait_for_selector(OUTLINE, state="visible")
    open_gallery(mac)
    mac.keyboard.press("Backspace")
    # 换工具的字母也不收：回到白板上还是「选择」，刚才选中的还选着
    mac.keyboard.press("p")
    mac.wait_for_function(SETTLED)
    mac.keyboard.press("Escape")  # 先取消库里选中的那块，再按一下才回白板
    mac.keyboard.press("Escape")
    mac.wait_for_selector(LIBRARY, state="detached")
    assert mac.get_attribute(TOOL.format("选择"), "aria-checked") == "true"
    assert note(mac) == "已选 1 项"
    assert [p.evaluate("() => whiteboard.state.strokes.length") for p in (mac, other)] == [2, 2]
    # 回到白板上，快捷键照常
    mac.keyboard.press("Backspace")
    wait_strokes(other, 1)


# ------------------------------------------------------------------- 确认框盖着


@pytest.mark.parametrize("key", ["Enter", "ControlOrMeta+Backspace", "ControlOrMeta+n"])
def test_a_question_keeps_the_keys_from_the_library_behind_it(browser, make_server, key):
    """选中一块白板，删文件夹的确认框开着：按键不能打开、删掉后面选中的那块，也不能在后面开面板。"""
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    before = names(mac)
    mac.click(card("期中复习提纲"))
    ask_to_delete_folder(mac)
    mac.keyboard.press(key)
    mac.wait_for_function(SETTLED)
    assert mac.is_visible(ASK)
    mac.keyboard.press("Escape")
    mac.wait_for_selector(ASK, state="detached")
    assert mac.is_visible(LIBRARY)
    assert mac.locator('[aria-label="新建白板"]:not(button):not(.leaving)').count() == 0
    assert names(mac) == before


def test_escape_closes_the_question_and_not_the_library(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(trashed=("苯的硝化",))), nav="回收站")
    mac.click(f'{LIBRARY} main button:has-text("清空")')
    mac.wait_for_selector(ASK)
    mac.keyboard.press("Escape")
    mac.wait_for_selector(ASK, state="detached")
    assert mac.is_visible(LIBRARY)
    assert names(mac) == ["苯的硝化"]


def test_return_does_not_press_a_button_behind_the_question(browser, make_server):
    """焦点落在后面的按钮上（Tab 走不过去，读屏软件和页面自己的代码还能放过去）：回车、空格都按不到它。"""
    mac = library(browser, make_server(prepare=seeded()), nav="全部白板")
    ask_to_delete_folder(mac)
    mac.focus(f'{LIBRARY} main button:has-text("新建白板")')
    assert mac.evaluate("() => !!document.activeElement.closest('.library')"), "焦点没走到白板库里，测不出来"
    mac.keyboard.press("Enter")
    mac.keyboard.press("Space")
    mac.wait_for_function(SETTLED)
    assert mac.is_visible(ASK) and mac.is_visible(LIBRARY)


def test_the_buttons_of_a_question_work_from_the_keyboard(browser, make_server):
    mac = library(browser, make_server(prepare=seeded(trashed=("苯的硝化",))), nav="回收站")
    mac.click(f'{LIBRARY} main button:has-text("清空")')
    mac.wait_for_selector(ASK)
    mac.keyboard.press("Tab")
    assert mac.evaluate("() => document.activeElement.textContent") == "取消"
    mac.keyboard.press("Tab")
    mac.keyboard.press("Enter")
    mac.wait_for_selector(ASK, state="detached")
    mac.wait_for_selector(card("苯的硝化"), state="detached")


def tab_to(page, label):
    """按 Tab 一直走到写着 ``label`` 的按钮上。"""
    for _ in range(40):
        page.keyboard.press("Tab")
        if page.evaluate("() => document.activeElement.textContent.trim()") == label:
            return
    raise AssertionError(f"按 Tab 走不到「{label}」")


IMPORT = ".import-dialog"
EXPORT = '.export-dialog[aria-label="导出"]'


def show_dialog(mac, dialog):
    if dialog == IMPORT:
        drop_pdf(mac, "教材.pdf", 3)
        mac.fill(f"{IMPORT} .export-range-field", "1-2")
    elif dialog == EXPORT:
        mac.click('#topbar button[aria-label="导出"]')
    else:
        open_dialog(mac)
        mac.keyboard.type("写不上字")
    mac.wait_for_selector(dialog)


@pytest.mark.parametrize("dialog", [IMPORT, EXPORT, FEEDBACK], ids=["import", "export", "feedback"])
def test_return_on_cancel_cancels(browser, server, dialog):
    """用 Tab 走到「取消」再按回车：取消，不是做对话框要做的那件事。"""
    mac = open_mac(browser, server.port)
    show_dialog(mac, dialog)
    sent = []
    mac.on("request", lambda r: sent.append(r.method) if r.method != "GET" and "/api/" in r.url else None)
    tab_to(mac, "取消")
    if dialog == IMPORT:  # 取消时把暂存在 Mac 上的原件删掉，导入是 POST
        with mac.expect_request(lambda r: r.method != "GET" and "/api/doc/stage/" in r.url):
            mac.keyboard.press("Enter")
    else:
        mac.keyboard.press("Enter")
    gone(mac, dialog)
    mac.wait_for_function(SETTLED)
    assert sent == (["DELETE"] if dialog == IMPORT else [])


@pytest.mark.parametrize("dialog", [IMPORT, EXPORT, FEEDBACK], ids=["import", "export", "feedback"])
def test_tab_stays_inside_the_dialog(browser, server, dialog):
    """对话框开着时按 Tab（或 Shift-Tab）转一圈又一圈，焦点一直在对话框里，不会走到后面盖住的按钮上。"""
    mac = open_mac(browser, server.port)
    show_dialog(mac, dialog)
    for key in ("Tab", "Shift+Tab"):
        seen = set()
        for _ in range(45):
            mac.keyboard.press(key)
            where = mac.evaluate(
                """(dialog) => {
                  const at = document.activeElement;
                  return at.closest(dialog) ? (at.getAttribute('aria-label') || at.textContent).trim() : null;
                }""",
                dialog,
            )
            assert where is not None, f"{key} 走到了对话框外面"
            seen.add(where)
        assert "取消" in seen


def test_return_presses_the_other_buttons_of_the_import_dialog_too(browser, server):
    """导入对话框：焦点在「取消全选」、某一页上时回车就是按它；不在按钮上时回车是「导入」。"""
    mac = open_mac(browser, server.port)
    board = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "教材.pdf", 3)
    mac.wait_for_selector(IMPORT)
    count = mac.locator(f"{IMPORT} .export-count")
    for button, chosen in [(".text-btn", 0), ('[aria-label="第 2 页"]', 1)]:
        mac.focus(f"{IMPORT} {button}")
        mac.keyboard.press("Enter")
        assert count.inner_text() == f"已选 {chosen} / 3 页"
    mac.focus(f'{IMPORT} .export-radio:has-text("每页后面加一页空白") input')
    mac.keyboard.press("Enter")
    wait_doc(mac, board)
    assert mac.evaluate(SOURCES) == [1]


def test_return_imports_after_clicking_a_page(browser, server):
    """用鼠标点掉一页再按回车：导入剩下的，不是把那一页又选上。"""
    mac = open_mac(browser, server.port)
    board = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "教材.pdf", 3)
    mac.click(f'{IMPORT} [aria-label="第 2 页"]')
    mac.keyboard.press("Enter")
    wait_doc(mac, board)
    assert mac.evaluate(SOURCES) == [0, 2]


def test_passing_the_page_field_keeps_the_chosen_pages(browser, server):
    """导入对话框：用 Tab 经过页码框，选好的页不变；点进去直接打字，换成打的那几页。"""
    mac = open_mac(browser, server.port)
    drop_pdf(mac, "教材.pdf", 3)
    count = mac.locator(f"{IMPORT} .export-count")
    field = f"{IMPORT} .export-range-field"

    def tab_past_the_field():
        for _ in range(20):
            mac.keyboard.press("Tab")
            if mac.evaluate("(field) => document.activeElement.matches(field)", field):
                return mac.keyboard.press("Tab")
        raise AssertionError("按 Tab 走不到页码框")

    mac.wait_for_selector(IMPORT)
    assert count.inner_text() == "已选 3 / 3 页"
    tab_past_the_field()
    assert count.inner_text() == "已选 3 / 3 页", "刚打开、全部选着的时候经过"
    mac.click(f'{IMPORT} [aria-label="第 2 页"]')
    tab_past_the_field()
    assert count.inner_text() == "已选 2 / 3 页", "选了几页之后经过"
    mac.click(f'{IMPORT} [aria-label="第 1 页"]')
    mac.click(field)
    mac.keyboard.type("2-3")
    assert count.inner_text() == "已选 2 / 3 页"
    assert mac.input_value(field) == "2-3"


def test_undo_does_nothing_while_the_question_to_clear_the_board_is_open(browser, server):
    mac = open_mac(browser, server.port)
    mouse_path(mac, FIRST)
    wait_strokes(mac, 1)
    mac.click('#topright button[aria-label="白板设置"]')
    mac.click('.panel-settings button:has-text("清空白板…")')
    mac.wait_for_selector(ASK)
    mac.keyboard.press("ControlOrMeta+z")
    mac.wait_for_function(SETTLED)
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 1
    mac.keyboard.press("Escape")
    mac.wait_for_selector(ASK, state="detached")
    mac.keyboard.press("ControlOrMeta+z")
    wait_strokes(mac, 0)


# ------------------------------------------------------------------- 新建白板的面板盖着白板库


@pytest.mark.parametrize("device", ["mac", "ipad"])
def test_the_new_board_panel_keeps_the_keys_from_the_library_behind_it(browser, make_server, device):
    """选中一块白板，新建白板的面板开着：回车不打开后面那块，⌘⌫ 不删它；Esc 只关面板。"""
    server = make_server(prepare=seeded())
    if device == "mac":
        page = library(browser, server, nav="全部白板")
        page.click(card("期中复习提纲"))
    else:
        page = open_touch(browser, server.port, picker=True)
        open_gallery(page)  # 打开时选中的就是当前这块
        page.click(f'{LIBRARY} .lib-nav:has-text("全部白板")')
    before, board = names(page), page.evaluate("() => __t.board().id")
    page.click(f"{LIBRARY} .lib-new")
    page.wait_for_selector(PANEL)
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("ControlOrMeta+Backspace")
    page.keyboard.press("Enter")
    page.wait_for_function(SETTLED)
    assert page.is_visible(PANEL) and page.is_visible(LIBRARY)
    page.keyboard.press("Escape")
    page.wait_for_selector(PANEL, state="detached")
    assert page.is_visible(LIBRARY) and names(page) == before
    assert page.evaluate("() => __t.board().id") == board


def test_return_opens_the_selected_board_not_the_button_behind_the_library(browser, make_server):
    """刚点「白板库」打开，焦点还在被盖住的那个按钮上：回车打开选中的白板，不是再按一次那个按钮。"""
    mac = open_at(browser, make_server(prepare=seeded()))
    open_gallery(mac)
    mac.keyboard.press("Enter")
    mac.wait_for_selector(LIBRARY, state="detached")


# ------------------------------------------------------------------- 改名改到一半，别的设备动了名单


def two_libraries(browser, make_server):
    server = make_server(prepare=seeded())
    return library(browser, server, nav="全部白板"), library(browser, server, nav="全部白板")


def start_renaming(page, name):
    page.click(card(name), button="right")
    page.click('.menu-item:has-text("重命名")')
    page.wait_for_selector(NAME)


def rename(page, old, new):
    start_renaming(page, old)
    page.fill(NAME, new)
    page.keyboard.press("Enter")
    page.wait_for_selector(card(new))


def test_a_half_typed_name_survives_a_change_made_on_another_device(browser, make_server):
    mac, other = two_libraries(browser, make_server)
    start_renaming(mac, "力学笔记")
    mac.keyboard.type("新名字打到一")
    rename(other, "苯的硝化", "苯的磺化")
    mac.wait_for_selector(card("苯的磺化"))
    assert mac.input_value(NAME) == "新名字打到一"
    mac.keyboard.type("半")
    mac.keyboard.press("Enter")
    other.wait_for_selector(card("新名字打到一半"))
    # 再改一次，从现在的名字开始，不是上次打到一半的
    start_renaming(mac, "新名字打到一半")
    assert mac.input_value(NAME) == "新名字打到一半"


def test_picking_characters_is_not_cut_off_by_another_device(browser, make_server):
    """输入法里还在选词（没上屏）时名单变了：选完的字要进得去，之后名单照样更新。"""
    mac, other = two_libraries(browser, make_server)
    start_renaming(mac, "力学笔记")
    ime = mac.context.new_cdp_session(mac)
    ime.send("Input.imeSetComposition", {"text": "li'xue", "selectionStart": 6, "selectionEnd": 6})
    assert mac.input_value(NAME) == "li'xue"
    rename(other, "苯的硝化", "苯的磺化")
    mac.wait_for_function("() => whiteboard.ui.boards.some((b) => b.name === '苯的磺化')")
    ime.send("Input.insertText", {"text": "理学"})
    mac.wait_for_selector(card("苯的磺化"))
    assert mac.input_value(NAME) == "理学"
    mac.keyboard.press("Enter")
    other.wait_for_selector(card("理学"))


# ------------------------------------------------------------------- 圈住别的设备正在编辑的框


def with_someone_typing(browser, server):
    """Mac 上写一笔、选「选择」；另一台正在一个文字框里打字。"""
    mac, other = open_pages(browser, server.port)
    mouse_path(mac, FIRST)
    wait_strokes(other, 1)
    other.tap('#toolbar [aria-label="文字"]')
    other.touchscreen.tap(400, 420)
    other.wait_for_selector(EDITOR, state="visible")
    other.keyboard.type("正在打")
    mac.wait_for_selector("#ui .text-lock:has-text('正在编辑')")
    mac.click(TOOL.format("选择"))
    return mac, other


def around_both(mac):
    box = text_box(mac)
    x0, y0 = min(box[0], 300) - 40, min(box[1], 300) - 40
    x1, y1 = max(box[2], 400) + 40, max(box[3], 330) + 40
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def words(page):
    return page.evaluate("() => whiteboard.state.strokes.filter((s) => s.tool === 'text').map((s) => s.x)")


def test_a_loop_leaves_out_the_box_someone_else_is_typing_in(browser, server):
    mac, other = with_someone_typing(browser, server)
    before = text_box(mac)
    mouse_path(mac, around_both(mac), 8)
    mac.wait_for_selector(STRIP, state="visible")
    assert note(mac) == "已选 1 项"
    mac.wait_for_selector(".notice:has-text('正在编辑这个文字框')")
    mouse_path(mac, [ON_FIRST, (ON_FIRST[0] + 200, ON_FIRST[1] + 80)], 8)
    mac.wait_for_function(SETTLED)
    assert text_box(mac) == pytest.approx(before, abs=0.5)
    mac.keyboard.press("Backspace")
    other.wait_for_function("() => whiteboard.state.strokes.every((s) => s.tool === 'text')")
    # 那边的编辑没被打断，接着打的字还在
    assert other.is_visible(EDITOR)
    other.keyboard.type("字")
    mac.wait_for_function("() => whiteboard.state.strokes.some((s) => s.x === '正在打字')")
    assert words(other) == ["正在打字"]


def both_selected_then_free(browser, server):
    """两样都圈住了，这时没有人在编辑。"""
    mac, other = with_someone_typing(browser, server)
    other.keyboard.press("Escape")
    mac.wait_for_selector("#ui .text-lock", state="detached")
    mouse_path(mac, around_both(mac), 8)
    mac.wait_for_function(f"() => document.querySelector('{STRIP} .strip-note')?.textContent === '已选 2 项'")
    return mac, other


def start_typing_there(mac, other):
    box = text_box(other)
    for _ in range(2):
        other.touchscreen.tap((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    other.wait_for_selector(EDITOR, state="visible")
    mac.wait_for_selector("#ui .text-lock:has-text('正在编辑')")


def test_a_box_someone_starts_typing_in_leaves_the_selection(browser, server):
    """先圈住了，另一台才开始编辑其中的框：这时按 ⌫ 也不能把它删掉。"""
    mac, other = both_selected_then_free(browser, server)
    start_typing_there(mac, other)
    assert note(mac) == "已选 1 项"
    mac.keyboard.press("Backspace")
    other.wait_for_function("() => whiteboard.state.strokes.length === 1")
    assert words(mac) == ["正在打"]
    assert other.is_visible(EDITOR)


def test_a_box_someone_starts_typing_in_goes_back_while_it_is_dragged(browser, server):
    """正拖着两样东西，另一台开始编辑其中的框：框回到原处，笔迹照样跟着手走。"""
    mac, other = both_selected_then_free(browser, server)
    before = text_box(mac)
    mac.mouse.move(*ON_FIRST)
    mac.mouse.down()
    mac.mouse.move(ON_FIRST[0] + 150, ON_FIRST[1] + 60, steps=6)
    mac.wait_for_function(
        "(x) => whiteboard.state.strokes.find((s) => s.tool === 'text').p[0] !== x", arg=words_at(other)
    )
    start_typing_there(mac, other)
    mac.mouse.move(ON_FIRST[0] + 200, ON_FIRST[1] + 80, steps=4)
    mac.mouse.up()
    mac.wait_for_function(SETTLED)
    assert text_box(mac) == pytest.approx(before, abs=0.5)
    assert note(mac) == "已选 1 项"
    # 笔迹在另一台上也到了新的地方
    ink = "() => whiteboard.state.strokes.find((s) => s.tool !== 'text').p[0]"
    other.wait_for_function(f"(x) => Math.abs(({ink})() - x) < 0.5", arg=mac.evaluate(ink))
    assert other.is_visible(EDITOR)


def words_at(page):
    return page.evaluate("() => whiteboard.state.strokes.find((s) => s.tool === 'text').p[0]")
