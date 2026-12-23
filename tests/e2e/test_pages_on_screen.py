"""文档板的页：屏幕上画着哪几页、笔迹在哪一页的什么地方（docs/backlog/029-test-audit-1218.md 第 2、3 项）。

原来的测试只看页的数据。审校让删掉的空白页继续画在屏幕上、让跳到别的设备之后不重画，测试照样过。
这里导入一份每页颜色不同的 PDF，在截图上数页：删完空白页只剩原来那几页，笔迹跟着自己那一页走；
点「前往」之后屏幕上是对方正在看的那一页。
"""

from __future__ import annotations

from e2e.screen import (
    PAGE_COLORS,
    carry,
    close,
    colored_pdf,
    ink,
    ink_box,
    moved,
    numbers,
    pages_drawn,
    settle,
    shot,
)
from e2e.support import MENU, finger_drag, menu_pick, open_mac, open_pages, wait_strokes
from e2e.test_chrome import native_mac, remote_ipad
from e2e.test_device_jump import settled
from e2e.test_doc_pages import DROP_FILE, SOURCES, wait_doc


def import_colored(mac, pages, size=(595, 842)):
    """把一份每页颜色不同的 PDF 拖进 Mac 窗口，全部导入。"""
    import base64

    before = mac.evaluate("() => whiteboard.state.id")
    data = base64.b64encode(colored_pdf(pages, size)).decode()
    mac.evaluate(DROP_FILE, ["讲义.pdf", "application/pdf", data])
    mac.wait_for_selector(".import-dialog")
    mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    return before


def wait_pages(page, want, x):
    """等页面图片取回来、画出来：屏幕上这一列依次是 ``want`` 这几页。图是一张张到的，等到齐为止。"""
    page.bring_to_front()
    page.wait_for_function(
        """() => { const r = whiteboard.renderer; const v = whiteboard.viewport.visibleRect(r.viewW, r.viewH);
             return !r.fullDirty && !r.dirty && whiteboard.state.layers.every((l, i) =>
               !l.src || l.y > v.y1 || l.y + l.height < v.y0 || !!r.images.get(i)); }"""
    )
    drawn = pages_drawn(page, x)
    assert numbers(drawn) == want, drawn
    return drawn


def fit_all(page):
    """菜单里的「回到内容」：整块板都放进窗口。Mac 上在缩放菜单，触摸设备上在「更多」。"""
    page.bring_to_front()
    page.click('#zoombar .zoom-val, #toolbar button[title="更多"]')
    menu_pick(page, "回到内容")
    settle(page)


def page_menu(mac, x, y, label):
    mac.bring_to_front()
    mac.mouse.click(x, y, button="right")
    mac.click(f'{MENU} .menu-item:has-text("{label}")')


def write_across(mac, x, y, length=60):
    """鼠标写一笔短横线，返回它在屏幕上的外框。"""
    mac.mouse.move(x, y)
    mac.mouse.down()
    mac.mouse.move(x + length, y, steps=10)
    mac.mouse.up()
    return ink_box(mac, (x - 10, y - 10, x + length + 10, y + 10))


def test_a_deleted_blank_page_is_gone_from_the_screen_and_the_ink_stays_on_its_page(browser, server):
    mac, other = open_pages(browser, server.port)
    before = import_colored(mac, 3, size=(500, 220))  # 矮的页：几页一起放进窗口时笔迹还够粗
    wait_doc(other, before)
    fit_all(mac)
    middle = 600  # 页居中，窗口中间这一列穿过每一页
    [first, *_] = wait_pages(mac, [1, 2, 3], middle)
    page_menu(mac, middle, (first[1] + first[2]) / 2, "在后面插入空白页")
    for page in (mac, other):
        page.wait_for_function(f"() => JSON.stringify(({SOURCES})()) === '[0,null,1,2]'")
    fit_all(mac)
    fit_all(other)
    column = other.viewport_size["width"] / 2
    with_blank = wait_pages(mac, [1, "空白", 2, 3], middle)
    on_other = wait_pages(other, [1, "空白", 2, 3], column)

    # 在空白页和它后面那一页上各写一笔
    mac.bring_to_front()
    mac.keyboard.press("p")
    _, blank_top, blank_bottom = with_blank[1]
    _, second_top, second_bottom = with_blank[2]
    assert write_across(mac, middle - 30, round((blank_top + blank_bottom) / 2))
    line = write_across(mac, middle - 30, round((second_top + second_bottom) / 2))
    wait_strokes(other, 2)
    around = (middle - 60, second_top + 5, middle + 60, second_bottom - 5)
    line_other = ink_box(other, carry(mac, other, around))
    assert line and line_other

    page_menu(mac, middle - 50, blank_top + 20, "删除这一空白页")
    mac.click('.dialog.ask button[title="删除"]')
    for page in (mac, other):
        page.wait_for_function(f"() => JSON.stringify(({SOURCES})()) === '[0,1,2]'")
    mac.wait_for_selector(".dialog.ask", state="detached")
    for page, x, was, ink_was in ((mac, middle, with_blank, line), (other, column, on_other, line_other)):
        # 删完什么都不点：屏幕上就只剩原来那三页，第二页顶到空白页的位置
        drawn = pages_drawn(page, x)
        assert numbers(drawn) == [1, 2, 3], drawn
        shift = drawn[0][2] - was[0][2]  # 画布矮了，整块可能重新居中
        assert abs(drawn[1][1] - was[1][1] - shift) <= 2
        # 空白页上那一笔没了，第二页上那一笔跟着页走
        gap = was[2][1] - was[1][1]
        want = moved(ink_was, 0, shift - gap)
        region = (x - 60, 120, x + 60, drawn[-1][2])  # 上面让开 Mac 的选项条
        assert close(ink_box(page, region), want), (ink_box(page, region), want)


def test_go_draws_what_the_mac_is_looking_at_on_the_ipad(browser, server):
    """无限白板：Mac 滚到很远的地方写一笔，iPad 点「前往」，iPad 屏幕正中画着那一笔。"""
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    mac.mouse.move(600, 400)
    for _ in range(4):
        mac.mouse.wheel(900, 1300)
    settle(mac)
    mac.mouse.move(540, 400)
    mac.mouse.down()
    mac.mouse.move(660, 400, steps=12)
    mac.mouse.up()
    wait_strokes(ipad, 1)
    middle = (430, 310, 750, 510)
    assert ink(ipad, middle) == 0
    ipad.bring_to_front()
    ipad.click("#status")
    ipad.click('.panel-status .device-row:has-text("Mac") button:has-text("前往")')
    ipad.wait_for_selector(".panel-status", state="detached")
    settled(ipad)
    line = ink_box(ipad, middle)
    assert line is not None, "跳过去之后 iPad 的屏幕中间是空的"
    assert abs((line[0] + line[2]) / 2 - 590) < 6 and abs((line[1] + line[3]) / 2 - 410) < 6
    assert line[2] - line[0] > 80


def test_go_draws_the_page_the_ipad_was_swiped_to_on_the_mac(browser, server):
    """文档板：iPad 上手指一下下往上划到第 4 页，Mac 点「前往」，Mac 屏幕中间画着第 4 页。"""
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    before = import_colored(mac, 6)
    wait_doc(ipad, before)
    ipad.bring_to_front()
    middle = (570, 380, 610, 420)

    def page_in_middle(page, box):
        # 数屏幕正中那一小块是哪一页的颜色
        pixels = shot(page, box).tobytes()
        color = tuple(pixels[:3])
        return next((i + 1 for i, c in enumerate(PAGE_COLORS) if max(abs(a - b) for a, b in zip(c, color)) <= 8), None)

    for _ in range(20):
        finger_drag(ipad, (590, 600), (590, 250), steps=10, hold_ms=0)
        ipad.wait_for_function("() => !whiteboard.viewAnim && !whiteboard.input.inertia")
        if page_in_middle(ipad, middle) == 4:
            break
    assert page_in_middle(ipad, middle) == 4
    mac.bring_to_front()
    assert page_in_middle(mac, (580, 400, 620, 440)) != 4
    mac.click("#status")
    row = mac.locator('.panel-connect .device-row:has-text("iPad")')
    row.locator('.device-place:has-text("第 4 页")').wait_for()
    row.locator('button:has-text("前往")').click()
    settled(mac)
    mac.keyboard.press("Escape")
    mac.wait_for_function("() => { const r = whiteboard.renderer; return !!r.images.get(3) && !r.fullDirty; }")
    assert page_in_middle(mac, (580, 400, 620, 440)) == 4


def test_pages_are_drawn_in_order_after_import(browser, server):
    """上面几个用例的前提：数页的办法本身认得出页和顺序。"""
    mac = open_mac(browser, server.port)
    import_colored(mac, 4)
    fit_all(mac)
    drawn = wait_pages(mac, [1, 2, 3, 4], 600)
    _, second, third, _ = [bottom - top for _label, top, bottom in drawn]
    assert abs(second - third) <= 2
