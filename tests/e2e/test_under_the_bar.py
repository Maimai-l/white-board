"""打开一块白板、跳到某一页时，最上面一条不能被 Mac 的顶栏挡住（docs/backlog/033-silent-data-loss.md 的 C10）。

顶栏盖在画布上面。以前第一页从画布的最上面开始摆，头一行字在顶栏底下，要自己往下拖才看得到。
这里导入一份每页最上面有一条色带的 PDF，截图上量色带：要整条露在顶栏下面。
"""

from __future__ import annotations

import base64
import time
from io import BytesIO

from PIL import Image, ImageDraw

from e2e.more import more_pick
from e2e.screen import ink_box, shot
from e2e.support import (
    LIBRARY,
    draw,
    gone,
    new_board,
    new_page,
    open_gallery,
    open_touch,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_chrome import native_mac, remote_ipad
from e2e.test_device_jump import settled
from e2e.test_doc_pages import DROP_FILE

FIRST = [(200, 30, 160), (220, 120, 0), (0, 130, 200)]  # 每页第一行的颜色
LATER = (0, 150, 60)  # 往下一点的另一条，和第一行一样高：量第一行露出来多少拿它比
LINE = 14  # 一条多高（点）


def striped_pdf(pages, size=(595, 842)):
    """每页贴着上沿一条色带，往下 80 点再有一条绿的。"""
    images = []
    for color in FIRST[:pages]:
        image = Image.new("RGB", (size[0] * 2, size[1] * 2), "white")
        pen = ImageDraw.Draw(image)
        pen.rectangle((0, 0, size[0] * 2, LINE * 2 - 1), fill=color)
        pen.rectangle((0, 160, size[0] * 2, 160 + LINE * 2 - 1), fill=LATER)
        for y in range(240, size[1] * 2 - 100, 48):
            pen.rectangle((150, y, size[0] * 2 - 150, y + 10), fill=(180, 180, 185))
        images.append(image)
    buffer = BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=144)
    return buffer.getvalue()


def open_window(browser, port):
    """Mac 应用的窗口：地址和应用打开的一样。"""
    page = new_page(browser, viewport=(1200, 800))
    page.goto(f"http://127.0.0.1:{port}/?role=mac&window=inset")
    wait_online(page)
    return page


def drop(mac, pages=2, **options):
    """把 PDF 拖进窗口，多于一页时在对话框里点导入。"""
    data = base64.b64encode(striped_pdf(pages, **options)).decode()
    mac.evaluate(DROP_FILE, ["讲义.pdf", "application/pdf", data])
    if pages > 1:
        mac.click(".import-dialog .lib-btn.primary")
        gone(mac, ".import-dialog")


def stripe(image, color):
    """截图上这种颜色的一条占着哪几行：``(上沿, 下沿)``，没有就是 None。"""
    rows = []
    for y in range(image.height):
        row = image.crop((0, y, image.width, y + 1)).getcolors(image.width)
        if sum(n for n, pixel in row if max(abs(a - b) for a, b in zip(pixel, color)) <= 12) > 100:
            rows.append(y)
    return (rows[0], rows[-1] + 1) if rows else None


def assert_first_line_shows(mac, color=FIRST[0], timeout=15):
    """页面的图取回来以后，第一行整条露在顶栏下面。"""
    until = time.monotonic() + timeout
    image = shot(mac)
    while not stripe(image, LATER):
        assert time.monotonic() < until, "页面的图一直没有画出来"
        image = shot(mac)
    later = stripe(image, LATER)
    bar = mac.locator("#topbar").bounding_box()
    under = bar["y"] + bar["height"]
    first = stripe(image, color)
    assert first and first[0] >= under, f"第一行 {first} 在顶栏底下（顶栏到 {under}）"
    # 边上那一行像素是半深的，算不算进来差一两行
    assert first[1] - first[0] >= later[1] - later[0] - 2, f"第一行只露出来一部分：{first}，应该和 {later} 一样高"
    return first


def test_the_first_line_of_an_imported_pdf_is_not_under_the_bar(browser, server):
    mac = open_window(browser, server.port)
    drop(mac)
    first = assert_first_line_shows(mac)
    bar = mac.locator("#topbar").bounding_box()
    assert first[0] - bar["height"] < 20  # 也不空出一大块


def test_a_pdf_dropped_on_the_library_opens_below_the_bar(browser, server):
    mac = open_window(browser, server.port)
    open_gallery(mac)
    drop(mac)
    mac.click(f'{LIBRARY} .lib-back:has-text("讲义")')  # 导入完成后「返回」回到新建的这份
    gone(mac, LIBRARY)
    assert_first_line_shows(mac)


def test_opening_a_pdf_for_the_first_time_on_another_computer(browser, server):
    """早就导入的文档，这台电脑上还没有打开过：也从第一行开始看。"""
    drop(open_window(browser, server.port))
    assert_first_line_shows(open_window(browser, server.port))


def test_back_to_content_keeps_a_whole_page_clear_of_the_bar(browser, server):
    mac = open_window(browser, server.port)
    drop(mac, pages=1)
    more_pick(mac, "回到内容")
    gone(mac, ".menu")
    assert_first_line_shows(mac)


def test_the_page_scrubber_stops_at_the_first_line(browser, server):
    mac = open_window(browser, server.port)
    drop(mac, pages=3)
    assert_first_line_shows(mac)
    track = mac.locator(".scrubber").bounding_box()
    for y, color in ((track["y"] + track["height"] / 2, FIRST[1]), (track["y"] + 4, FIRST[0])):
        mac.mouse.move(1200 - 6, track["y"] + 40)
        mac.wait_for_selector('.scrubber[data-state="active"]')
        thumb = mac.locator(".scrubber-hit").bounding_box()
        mac.mouse.move(thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2)
        mac.mouse.down()
        mac.mouse.move(thumb["x"] + thumb["width"] / 2, y, steps=10)
        mac.mouse.up()
        assert_first_line_shows(mac, color)


def test_going_to_the_top_of_a_page_the_ipad_is_on(browser, server):
    """iPad 停在第一页顶上，Mac 点「前往」：iPad 上看得到的第一行，Mac 上也看得到。"""
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    drop(mac)
    assert_first_line_shows(mac)
    ipad.wait_for_selector(".scrubber:not([hidden])", state="attached")
    mac.bring_to_front()
    mac.click("#status")
    row = mac.locator('.panel-connect .device-row:has-text("iPad")')
    row.locator('.device-place:has-text("第 1 页")').wait_for()
    row.locator('button:has-text("前往")').click()
    settled(mac)
    gone(mac, ".panel")
    assert_first_line_shows(mac)


def test_what_is_written_at_the_top_of_a_note_shows_on_the_mac(browser, server):
    """向下延伸的白板：iPad 贴着纸的上沿写一行，Mac 第一次打开和点「回到内容」都看得见整行。"""
    ipad = open_touch(browser, server.port)
    new_board(ipad)
    draw(ipad, [(200, 12), (260, 30), (320, 12), (380, 30)])
    wait_strokes(ipad, 1)
    mac = open_window(browser, server.port)
    wait_strokes(mac, 1)
    whole = (190, 53, 405, 140)  # 顶栏下面、选项条左边
    opened = ink_box(mac, whole)
    more_pick(mac, "回到内容")
    gone(mac, ".menu")
    fitted = ink_box(mac, whole)
    for seen in (opened, fitted):
        assert seen and seen[1] > 55, (opened, fitted)
        assert abs((seen[3] - seen[1]) - (opened[3] - opened[1])) <= 2


def test_a_board_seen_for_the_first_time_on_the_mac_is_clear_of_the_bar(browser, server):
    """四向延伸的白板，这台 Mac 上第一次打开：写过的都放进顶栏下面那一截，最上面的不在顶栏底下，上下留的空一样。"""
    ipad = remote_ipad(browser, server.port)
    ipad.evaluate(
        "(s) => __t.addStrokes([s])",
        {
            "id": "tall",
            "tool": "marker",
            "color": "#1b1b1f",
            "w": 12,
            "p": [500, 0, 0.5, 500, 3000, 0.5],
        },
    )
    wait_delivered(ipad)
    mac = open_window(browser, server.port)
    wait_strokes(mac, 1)
    bar = mac.locator("#topbar").bounding_box()
    under = bar["y"] + bar["height"]
    left, _ = mac.evaluate("() => __t.toWindow(400, 0)")
    right, _ = mac.evaluate("() => __t.toWindow(600, 0)")
    box = ink_box(mac, (left, under, right, 800))
    above, below = box[1] - under, 800 - box[3]
    assert above > 2 and abs(above - below) <= 3, f"上面空 {above}，下面空 {below}"
