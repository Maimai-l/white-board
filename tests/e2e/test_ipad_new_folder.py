"""iPad 边栏的「新建文件夹」是列表最后的一整行（docs/backlog/038-ipad-new-folder.md）：和别的行一样高、
一样对齐，点了就在那一行起名；一个文件夹都没有时不显示「文件夹」标题。Mac 上还是标题右边的加号。"""

from __future__ import annotations

import pytest

from e2e.support import (
    folder_row,
    gone,
    new_folder,
    open_gallery,
    open_mac,
    open_pages,
    open_touch,
)

SIDE = ".gallery.library:not(.leaving) .lib-side"
NEW_ROW = f'{SIDE} button:has-text("新建文件夹")'
HEADING = f'{SIDE} h2:text-is("文件夹")'
NAMING = f'{SIDE} input[aria-label="文件夹名称"]'
BOARD = ".board-item[data-board]"

# 边栏从上到下看得见的行上写的字；正在起名的那一行写成「[起名]」
ROWS = f"""() => [...document.querySelectorAll('{SIDE} h2, {SIDE} .lib-nav')]
  .filter((row) => row.getClientRects().length)
  .map((row) => row.querySelector('input') ? '[起名]'
    : (row.querySelector('.lib-nav-label') || row).textContent)"""

# 名字框整个露在边栏里、键盘上面
NAMING_IS_VISIBLE = f"""() => {{
  const input = document.querySelector('{NAMING}');
  if (!input) return false;
  const row = input.closest('.lib-nav').getBoundingClientRect();
  const side = document.querySelector('{SIDE}').getBoundingClientRect();
  const bottom = Math.min(side.bottom, visualViewport.offsetTop + visualViewport.height);
  if (row.top < side.top || row.bottom > bottom) return false;
  return document.elementFromPoint(row.left + row.width / 2, row.bottom - 6)?.closest('.lib-nav') === input.closest('.lib-nav');
}}"""

# iPad 的屏幕键盘弹出来时窗口不变，只有 visualViewport 变矮。浏览器里弹不出键盘，这里照样子报给页面
KEYBOARD = """(height) => {
  Object.defineProperty(visualViewport, 'height', { configurable: true, get: () => innerHeight - height });
  visualViewport.dispatchEvent(new Event('resize'));
}"""


@pytest.fixture
def ipad(browser, server):
    page = open_touch(browser, server.port, picker=True)
    open_gallery(page)
    return page


def box(page, selector):
    return page.locator(selector).bounding_box()


def with_folders(count):
    """``make_server(prepare=…)`` 用：已经有「第 01 课」到「第 NN 课」``count`` 个文件夹。"""

    def run(config):
        from whiteboard.store import BoardStore

        store = BoardStore(config.data_dir)
        for number in range(1, count + 1):
            store.create_folder(f"第 {number:02d} 课")

    return run


def open_both(browser, server):
    """Mac 和 iPad，都开着白板库。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    open_gallery(mac)
    open_gallery(ipad)
    return mac, ipad


@pytest.mark.webkit
def test_the_first_folder_is_made_from_the_row_and_brings_the_heading(ipad):
    assert ipad.evaluate(ROWS) == ["最近", "全部白板", "新建文件夹", "回收站", "设置"]
    ipad.tap(NEW_ROW)
    ipad.wait_for_selector(NAMING)
    # 就在这一行起名，不弹窗；这时还没有文件夹，也不冒出标题
    assert ipad.evaluate(ROWS) == ["最近", "全部白板", "[起名]", "回收站", "设置"]
    assert ipad.locator(".dialog").count() == 0
    ipad.keyboard.type("英语")
    ipad.keyboard.press("Enter")
    ipad.wait_for_selector(folder_row("英语"))
    assert ipad.evaluate(ROWS) == ["最近", "全部白板", "文件夹", "英语", "新建文件夹", "回收站", "设置"]
    # 删掉最后一个文件夹，标题跟着没有
    ipad.click(folder_row("英语"), button="right")
    ipad.tap('.menu .menu-item:has-text("删除文件夹")')
    ipad.tap('.dialog button[title="删除"]')
    ipad.wait_for_selector(HEADING, state="detached")
    assert ipad.evaluate(ROWS) == ["最近", "全部白板", "新建文件夹", "回收站", "设置"]


def test_the_row_is_as_tall_as_the_others_and_lines_up_with_them(ipad):
    """44 点高，图标和字与别的行上下对齐，加号没有了；起名时就在原来的位置，不跳。"""

    def measure():
        row, other = box(ipad, NEW_ROW), box(ipad, f'{SIDE} .lib-nav:has-text("全部白板")')
        assert row["height"] == other["height"] == 44
        assert (row["x"], row["width"]) == (other["x"], other["width"])
        for part in (".lib-nav-icon svg", ".lib-nav-label"):
            ours = box(ipad, f"{NEW_ROW} >> {part}")
            theirs = box(ipad, f'{SIDE} .lib-nav:has-text("全部白板") >> {part}')
            assert ours["x"] == theirs["x"] and ours["height"] == theirs["height"]
        ipad.tap(NEW_ROW)
        ipad.wait_for_selector(NAMING)
        assert box(ipad, f"{SIDE} .lib-nav.editing") == row
        ipad.keyboard.press("Enter")
        gone(ipad, NAMING)

    measure()  # 一个文件夹都没有
    ipad.wait_for_selector(HEADING)
    measure()  # 有文件夹
    assert ipad.locator(f"{SIDE} .lib-side-head button").count() == 0


def test_esc_a_taken_name_and_tapping_away_work_as_before(ipad):
    # Esc：按默认名建，和 Mac 上一样
    ipad.tap(NEW_ROW)
    ipad.wait_for_selector(NAMING)
    ipad.keyboard.type("物理")
    ipad.keyboard.press("Escape")
    ipad.wait_for_selector(folder_row("未命名文件夹"))

    # 重名：提示，留在原处接着改
    ipad.tap(NEW_ROW)
    ipad.wait_for_selector(NAMING)
    ipad.keyboard.type("未命名文件夹")
    ipad.keyboard.press("Enter")
    ipad.wait_for_selector('.notice:has-text("同名")')
    assert ipad.evaluate("() => document.activeElement.getAttribute('aria-label')") == "文件夹名称"
    ipad.keyboard.type("化学")

    # 点别处：按输入的名字建
    ipad.tap(f"{SIDE} .lib-side-title")
    ipad.evaluate("() => document.activeElement.blur()")  # 收起键盘
    ipad.wait_for_selector(folder_row("化学"))
    assert sorted(ipad.evaluate(ROWS)[3:5]) == sorted(["未命名文件夹", "化学"])


@pytest.mark.webkit
def test_with_many_folders_the_row_scrolls_and_the_name_stays_in_sight(browser, make_server):
    mac, ipad = open_both(browser, make_server(prepare=with_folders(24)))
    ipad.wait_for_selector(folder_row("第 24 课"))
    # 跟着列表滚：一开始在屏幕下面，滚到底才看得见
    height = ipad.viewport_size["height"]
    assert box(ipad, NEW_ROW)["y"] > height
    ipad.locator(NEW_ROW).scroll_into_view_if_needed()
    assert box(ipad, NEW_ROW)["y"] + 44 <= height

    ipad.tap(NEW_ROW)
    ipad.wait_for_function(NAMING_IS_VISIBLE)
    # 别的设备这时加了文件夹，边栏重画，名字框还是看得见、打了的字还在
    ipad.keyboard.type("第 99")
    new_folder(mac, "第 25 课")
    ipad.wait_for_selector(folder_row("第 25 课"), state="attached")
    ipad.wait_for_function(NAMING_IS_VISIBLE)
    ipad.keyboard.type(" 课")
    ipad.keyboard.press("Enter")
    # 建好之后边栏停在原处，不跳回最上面
    ipad.wait_for_selector(folder_row("第 99 课"))
    for row in (folder_row("第 99 课"), NEW_ROW):
        there = box(ipad, row)
        assert 0 <= there["y"] and there["y"] + 44 <= height, row


@pytest.mark.webkit
@pytest.mark.parametrize("folders", [6, 24])
def test_the_keyboard_does_not_cover_the_name(browser, make_server, folders):
    """键盘弹出来盖住下面一截：正在起名的那一行挪到键盘上面；键盘收起后边栏还原。"""
    mac, ipad = open_both(browser, make_server(prepare=with_folders(folders)))
    ipad.wait_for_selector(folder_row(f"第 {folders:02d} 课"), state="attached")
    ipad.locator(NEW_ROW).scroll_into_view_if_needed()
    scroll = (
        f"() => {{ const n = document.querySelector('{SIDE} .lib-nav-list'); return n.scrollHeight - n.clientHeight; }}"
    )
    room = ipad.evaluate(scroll)
    ipad.tap(NEW_ROW)
    ipad.wait_for_selector(NAMING)
    ipad.evaluate(KEYBOARD, 420)
    ipad.wait_for_function(NAMING_IS_VISIBLE)
    # 键盘开着时别的设备加了文件夹，边栏重画：还是不被盖住
    new_folder(mac, "第 00 课")
    ipad.wait_for_selector(folder_row("第 00 课"), state="attached")
    ipad.wait_for_function(NAMING_IS_VISIBLE)
    # 键盘收起：只多了一行，键盘占的那一截没有留下空白
    ipad.evaluate(KEYBOARD, 0)
    assert ipad.evaluate(scroll) == (0 if folders == 6 else room + 44 + 2)


def test_the_keyboard_does_not_cover_a_folder_being_renamed(browser, make_server):
    ipad = open_touch(browser, make_server(prepare=with_folders(10)).port, picker=True)
    open_gallery(ipad)
    ipad.wait_for_selector(folder_row("第 10 课"))
    ipad.click(folder_row("第 10 课"), button="right")
    ipad.tap('.menu .menu-item:has-text("重命名")')
    ipad.wait_for_selector(NAMING)
    ipad.evaluate(KEYBOARD, 420)
    ipad.wait_for_function(NAMING_IS_VISIBLE)


def drag_card(page, target):
    """按住白板卡片拖到 ``target`` 上，返回停在那里时边栏里亮着的行；然后松手。"""
    card, spot = box(page, f"{BOARD} .board-card"), box(page, target)
    cdp = page.context.new_cdp_session(page)

    def touch(kind, x=None, y=None):
        points = [] if x is None else [{"x": x, "y": y, "id": 1, "radiusX": 8, "radiusY": 8}]
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    x0, y0 = card["x"] + card["width"] / 2, card["y"] + card["height"] / 2
    x1, y1 = spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2
    touch("touchStart", x0, y0)
    for step in range(1, 13):
        touch("touchMove", x0 + (x1 - x0) * step / 12, y0 + (y1 - y0) * step / 12)
    page.wait_for_selector(".board-item.lifted")
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    lit = page.locator(".drop-target").all_text_contents()
    touch("touchEnd")
    gone(page, ".board-item.lifted")
    cdp.detach()
    return lit


def test_a_board_cannot_be_dropped_on_the_new_folder_row(ipad):
    new_folder(ipad, "数学")
    ipad.wait_for_selector(folder_row("数学"))
    assert drag_card(ipad, NEW_ROW) == []
    assert ipad.locator(NAMING).count() == 0, "松手不能当成点了这一行"
    assert ipad.locator(f"{folder_row('数学')} .lib-nav-count").inner_text() == "0"
    # 对照：同样的手势拖到文件夹上，那一行亮起来，白板进去
    assert drag_card(ipad, folder_row("数学")) == ["数学0"]
    ipad.wait_for_selector(f"{folder_row('数学')} .lib-nav-count:text-is('1')")


def test_without_permission_to_manage_boards_there_is_no_row(browser, server, monkeypatch):
    """没有「管理白板」的设备进不了白板库；权限在白板库正在打开的时候被收回，画出来的库里也没有这一行。"""
    import whiteboard.netinfo as netinfo

    monkeypatch.setattr(netinfo, "is_local_request", lambda request: False)  # 模拟局域网上的其他设备
    library = 'button[aria-label="白板库"]'

    def allow(on):
        server.config.set_remote_permission("manage", on)
        server.refresh_permissions()
        ipad.wait_for_selector(library, state="attached" if on else "detached")

    ipad = open_touch(browser, server.port, picker=True)
    assert ipad.locator(library).count() == 0
    allow(True)
    open_gallery(ipad)
    ipad.wait_for_selector(NEW_ROW)
    allow(False)
    gone(ipad, ".gallery")

    allow(True)
    held = []
    ipad.route("**/api/apps", lambda route: held.append(route))  # 白板库等着这份名单，还没画出来
    with ipad.expect_request("**/api/apps"):
        ipad.click(library)
    allow(False)
    held[0].continue_()
    ipad.wait_for_selector(f'{SIDE} .lib-nav:has-text("全部白板")')
    assert ipad.locator(f'{SIDE} [aria-label="新建文件夹"], {NEW_ROW}').count() == 0


def test_the_mac_keeps_the_plus_next_to_the_heading(browser, server):
    mac = open_mac(browser, server.port)
    open_gallery(mac)
    assert mac.evaluate(ROWS) == ["最近", "全部白板", "文件夹", "回收站", "设置"]
    assert mac.locator(NEW_ROW).count() == 0
    plus, heading = box(mac, f'{SIDE} button[aria-label="新建文件夹"]'), box(mac, HEADING)
    assert plus["x"] > heading["x"] + heading["width"]
    assert abs((plus["y"] + plus["height"] / 2) - (heading["y"] + heading["height"] / 2)) <= 2
    new_folder(mac, "数学")
    mac.wait_for_selector(folder_row("数学"))
    assert mac.evaluate(ROWS) == ["最近", "全部白板", "文件夹", "数学", "回收站", "设置"]
