"""点一下打字，字号和旁边的字一样（docs/backlog/024-form-field-detection.md「缩小后的做法」）。

黑盒：在一页有大标题、正文、小字说明的 PDF 上，拿「文字」点每一种字的右边，打和它一样的字，
在截图上量两边的字各有多高。以前整页只用一个字号（出现最多的那个），标题旁边打出来的也是正文那么大。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink_box, is_letter
from e2e.support import go_offline, go_online, open_mac, open_pages
from e2e.test_text import EDITOR, SELECTION, STRIP, TEXT_MAC, drop, wait_text

# 每一段：写在哪里（离纸的左边、上边多远，pt）、字号、字
TITLE = (72, 90, 30, "Height")
BODY = [(72, 180 + 18 * i, 12, "Height of the body text on this page") for i in range(8)]
NOTE = (72, 360, 7, "Height")
SIZE = (595, 842)


def as_tall(height):
    """和 ``height`` 一样高，容得下字体不同。

    打的字用界面字体，PDF 里是 Helvetica：同一个字号，大写字母的高矮随字体变。没有别的字体时退到 FreeSerif，
    H 只有字号的 0.65 倍上下，Helvetica 是 0.72，差将近一成；再加上小字只有 8 个像素高，截图上差一两个像素。
    要认出来的错是「用了整页的字号 12」：标题（30）会矮六成，小字（7）会高七成（13 比 8 个像素），离两成都很远。
    """
    return pytest.approx(height, rel=0.2, abs=2)


def paper_pdf(marks, extra="", place=lambda x, y: (1, 0, 0, 1, x, SIZE[1] - y), scaled=False):
    """一页 PDF。``scaled``：字号写在变换里（``1 Tf`` 加放大的 ``Tm``），Word 和很多表单这样写。"""
    ops = ["BT"]
    for x, y, size, words in marks:
        *turn, e, f = place(x, y)
        k = size if scaled else 1
        a, b, c, d = (value * k for value in turn)
        ops.append(f"/F1 {1 if scaled else size} Tf {a} {b} {c} {d} {e} {f} Tm ({words}) Tj")
    stream = " ".join([*ops, "ET"]).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {SIZE[0]} {SIZE[1]}] {extra} /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


PLAIN = paper_pdf([TITLE, *BODY, NOTE])


def open_paper(page, data=PLAIN, wait=True):
    drop(page, "讲义.pdf", "application/pdf", data)
    page.click(TEXT_MAC)
    page.evaluate("() => __t.lookAt(297, 250, 1.6)")
    page.wait_for_function("() => __t.bodySizesKnown()")
    if wait:
        page.wait_for_function("() => __t.nearbyTextKnown()")


def window(page, x, y):
    return page.evaluate("([x, y]) => __t.toWindow(x, y)", [x, y])


def tall(page, x0, x1, baseline, size):
    """白板上 ``x0`` 到 ``x1`` 之间、坐在 ``baseline`` 上下的那一行字有多高（屏幕像素）。"""
    left, top = window(page, x0, baseline - size)
    right, bottom = window(page, x1, baseline + 0.35 * size)
    found = ink_box(page, (left, top, right, bottom), is_letter)
    assert found, "没有画出字来"
    return found[3] - found[1]


def type_beside(page, mark, at=260):
    """在 ``mark`` 这一行字的右边点一下，打 Height，返回打出来的和旁边的大写 H 各多高。

    只量 H：同一个字号，换一套字体，g 往下伸多长差得很多（CI 的 WebKit 上差 2 个像素）。"""
    x, y, size, _words = mark
    page.mouse.click(*window(page, at, y - 0.35 * size))
    page.wait_for_selector(EDITOR, state="visible")
    page.keyboard.type("Height")
    page.keyboard.press("Escape")
    page.wait_for_selector(SELECTION, state="visible")
    page.keyboard.press("Escape")
    page.wait_for_selector(SELECTION, state="hidden")
    return tall(page, at - 2, at + 0.7 * size, y, size), tall(page, x - 2, x + 0.7 * size, y, size)


@pytest.mark.webkit
@pytest.mark.parametrize("mark", [TITLE, BODY[3], NOTE], ids=["标题", "正文", "小字"])
def test_text_typed_beside_other_text_is_as_tall(browser, server, mark):
    mac = open_mac(browser, server.port)
    open_paper(mac)
    typed, beside = type_beside(mac, mark, at=330 if mark is BODY[3] else 260)
    assert typed == as_tall(beside)


def test_just_below_a_line_follows_it_and_far_from_text_follows_the_page(browser, server):
    """这一行左边没有字：贴着标题下面点，和标题一样；离哪里的字都远，和以前一样是整页正文的字号。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    x, y, size, _words = TITLE
    mac.mouse.click(*window(mac, x + 20, y + size))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("H")
    title = tall(mac, 60, x + 0.7 * size, y, size)  # 只有大写的 H
    below = ink_box(mac, (*window(mac, x + 15, y + 0.35 * size), *window(mac, x + 60, y + 2 * size)), is_letter)
    assert below[3] - below[1] == as_tall(title)
    mac.keyboard.press("Escape")
    mac.keyboard.press("Escape")

    mac.mouse.click(*window(mac, 300, 420))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("Height")
    far = ink_box(mac, (*window(mac, 298, 405), *window(mac, 308, 435)), is_letter)  # 只量 H
    assert far[3] - far[1] == as_tall(tall(mac, 70, 80, BODY[0][1], 12))


def sideways(x, y):
    """纸横着放的页（``/Rotate 90``）上，看起来正着的字：纸面坐标里是竖着写的。"""
    return (0, 1, -1, 0, y, x)


@pytest.mark.parametrize("kind", ["旋转", "裁剪"])
def test_turned_and_cropped_pages(browser, server, kind):
    """转了 90° 的页、裁掉一截的页：按屏幕上看到的位置找旁边的字。"""
    marks = [TITLE, *BODY, NOTE]
    if kind == "旋转":
        data = paper_pdf(marks, "/Rotate 90", sideways, scaled=True)  # 看到的宽 842、高 595
    else:  # 左边裁掉 50、上面裁掉 60：字在纸上的位置相应挪开
        data = paper_pdf([(x + 50, y + 60, *rest) for x, y, *rest in marks], "/CropBox [50 0 595 782]", scaled=True)
    mac = open_mac(browser, server.port)
    open_paper(mac, data)
    for mark in (TITLE, NOTE):
        typed, beside = type_beside(mac, mark)
        assert typed == as_tall(beside)


def test_a_click_before_the_page_is_read_still_ends_up_with_the_right_size(browser, server):
    """刚打开就点（字的位置还没取回来）：光标马上出来，取回来以后换成旁边的字号，打的字不丢。"""
    mac = open_mac(browser, server.port)
    held = []
    mac.route("**/api/doc/*/*/text", lambda route: held.append(route))
    open_paper(mac, wait=False)
    x, y, size, _words = TITLE
    mac.mouse.click(*window(mac, 260, y - 0.35 * size))
    mac.wait_for_selector(EDITOR, state="visible")
    small = mac.locator(EDITOR).bounding_box()["height"]
    assert held, "没有去取这一页的字"
    for route in held:
        route.continue_()
    mac.wait_for_function("() => __t.nearbyTextKnown()")
    assert mac.locator(EDITOR).bounding_box()["height"] > 2 * small
    mac.keyboard.type("Height")
    typed, beside = tall(mac, 258, 260 + 0.7 * size, y, size), tall(mac, x - 2, x + 0.7 * size, y, size)  # 只量 H
    assert typed == as_tall(beside)


def test_the_text_on_the_page_is_read_again_after_the_connection_comes_back(browser, server):
    """打开时没连上，没读到旁边的字：连上以后再读，点一下打的字还是和旁边一样大。"""
    mac = open_mac(browser, server.port)
    mac.route("**/api/doc/*/*/text", lambda route: route.abort())
    with mac.expect_event("requestfailed", lambda request: request.url.endswith("/text")):
        open_paper(mac, wait=False)
    mac.unroute("**/api/doc/*/*/text")
    go_offline(mac)
    go_online(mac)
    mac.wait_for_function("() => __t.nearbyTextKnown()")
    typed, beside = type_beside(mac, TITLE)
    assert typed == as_tall(beside)


def test_a_size_the_user_picked_and_the_box_above_come_first(browser, server):
    """选项条上刚选好的字号，比旁边的字优先；接着自己打的框往下写，也还是跟那个框。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator("[role=menu] [role=menuitemradio]").nth(3).click()
    x, y, size, _words = NOTE
    mac.mouse.click(*window(mac, 260, y - 0.35 * size))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("First")
    mac.keyboard.press("Escape")
    wait_text(other, "First")
    [first] = other.evaluate("() => __t.texts()")
    assert first["fs"] > 12
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    mac.mouse.click(*window(mac, 262, first["p"][4] + 8))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("Second")
    wait_text(other, "Second")
    assert [t["fs"] for t in other.evaluate("() => __t.texts()")] == [first["fs"]] * 2
