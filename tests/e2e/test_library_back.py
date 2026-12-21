"""白板库顶上的返回按钮（docs/backlog/018-library-back.md）：写着正在编辑的那块白板的名字，
点一下关掉白板库回到那块白板。Mac 上用鼠标，iPad 上用手指；别的设备换了白板，按钮跟着换。"""

from __future__ import annotations

from e2e.support import (
    draw,
    finger_tap,
    gone,
    menu_pick,
    new_board,
    open_gallery,
    open_mac,
    open_pages,
    stroke_count,
    wait_strokes,
)

BACK = ".gallery.library:not(.leaving) .lib-back"
TITLE = ".gallery.library:not(.leaving) .lib-title"
CURRENT_NAME = """() => {
  const card = document.querySelector(`.board-item[data-board="${whiteboard.state.id}"] .board-name`);
  return card && (card.value || card.textContent);
}"""


def back_label(page):
    return page.text_content(f"{BACK} .lib-back-label")


def go(page, label):
    """点边栏里的一行，等标题换成它。"""
    page.click(f'.lib-side .lib-nav:has(.lib-nav-label:text-is("{label}"))')
    page.wait_for_function(
        "(label) => document.querySelector('.gallery.library:not(.leaving) .lib-title').textContent === label",
        arg=label,
    )


def test_the_back_button_returns_to_the_board_being_edited_on_the_mac(browser, server):
    mac = open_mac(browser, server.port)
    draw(mac, [(300, 300), (420, 360)])
    wait_strokes(mac, 1)
    board = mac.evaluate("() => whiteboard.state.id")
    open_gallery(mac)
    mac.wait_for_selector(BACK)
    assert back_label(mac) == mac.evaluate(CURRENT_NAME)
    assert mac.get_attribute(BACK, "aria-label") == f"返回 {back_label(mac)}"
    # 按钮在标题前面
    back_box, title_box = mac.locator(BACK).bounding_box(), mac.locator(TITLE).bounding_box()
    assert back_box["x"] + back_box["width"] <= title_box["x"]

    # 换到别的栏也在，点一下回到那块白板
    for label in ("全部白板", "回收站", "设置"):
        go(mac, label)
        mac.wait_for_selector(BACK)
    mac.click(BACK)
    gone(mac, ".gallery")
    assert mac.evaluate("() => whiteboard.state.id") == board
    assert stroke_count(mac) == 1


def test_a_long_board_name_is_cut_short_in_the_back_button(browser, server):
    mac = open_mac(browser, server.port)
    board = mac.evaluate("() => whiteboard.state.id")
    open_gallery(mac)
    mac.click(f'.board-item[data-board="{board}"]', button="right")
    menu_pick(mac, "重命名")
    mac.wait_for_function("(id) => document.activeElement.dataset.focusKey === 'name:' + id", arg=board)
    long_name = "高二物理第三章电磁感应课堂笔记和习题讲解"
    mac.keyboard.type(long_name)
    mac.keyboard.press("Enter")
    mac.wait_for_function("(name) => whiteboard.ui.boards.some(b => b.name === name)", arg=long_name)
    mac.wait_for_function(
        f"(name) => document.querySelector('{BACK} .lib-back-label').textContent === name", arg=long_name
    )
    label = mac.locator(f"{BACK} .lib-back-label")
    assert label.evaluate("(span) => span.scrollWidth > span.clientWidth")
    assert mac.locator(BACK).bounding_box()["width"] <= 220
    # 标题照样看得见
    assert mac.locator(TITLE).bounding_box()["width"] > 20


def test_the_back_button_follows_the_board_another_device_switched_to(browser, server):
    """iPad 开着白板库时 Mac 换了一块白板：按钮换成那块的名字，点它就回到那块白板。"""
    mac, ipad = open_pages(browser, server.port)
    first = ipad.evaluate("() => whiteboard.state.id")
    ipad.tap('#topleft button[aria-label="白板库"]')
    ipad.wait_for_selector(BACK)
    second = new_board(mac, "笔记")
    assert second != first
    ipad.wait_for_function("(id) => whiteboard.state.id === id", arg=second)
    ipad.wait_for_function(f"() => document.querySelector('{BACK} .lib-back-label').textContent === ({CURRENT_NAME})()")
    finger_tap(ipad, BACK)
    gone(ipad, ".gallery")
    assert ipad.evaluate("() => whiteboard.state.id") == second
    assert mac.evaluate("() => whiteboard.state.id") == second


def test_the_back_button_sits_above_the_large_title_on_the_ipad(browser, server):
    """iPad 上像系统的导航栏：返回在左上，大标题在它下面一行；按钮高 44。"""
    _mac, ipad = open_pages(browser, server.port)
    board = ipad.evaluate("() => whiteboard.state.id")
    ipad.tap('#topleft button[aria-label="白板库"]')
    ipad.wait_for_selector(BACK)
    ipad.wait_for_function("() => document.getAnimations().every(a => a.playState !== 'running')")
    back_box, title_box = ipad.locator(BACK).bounding_box(), ipad.locator(TITLE).bounding_box()
    assert back_box["y"] + back_box["height"] <= title_box["y"] + 1
    assert back_box["height"] >= 44
    finger_tap(ipad, BACK)
    gone(ipad, ".gallery")
    assert ipad.evaluate("() => whiteboard.state.id") == board
