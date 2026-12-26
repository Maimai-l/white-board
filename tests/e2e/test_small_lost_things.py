"""平时会碰到的几处小毛病（docs/backlog/033-silent-data-loss.md 的 C3 到 C5）。"""

from __future__ import annotations

import io

import pytest

from e2e.screen import ink
from e2e.support import draw, fire, go_offline, open_mac, open_pages, poll_page, wait_strokes
from e2e.test_export_matches_screen import import_image

Image = pytest.importorskip("PIL.Image")

LINE = [(540, 300), (590, 320), (640, 300)]
BOX = (530, 285, 650, 335)


@pytest.mark.webkit
@pytest.mark.parametrize("next_pointer", [1, 2])
def test_a_stroke_whose_pen_up_never_came_is_kept(browser, server, next_pointer):
    """抬笔那一下被系统拿走了，页面没收到：接着写下一笔时，前一笔还在，两台上都是两笔。"""
    mac, ipad = open_pages(browser, server.port)
    fire(ipad, "down", *LINE[0])
    for x, y in LINE[1:]:
        fire(ipad, "move", x, y)
    draw(ipad, [(x, y + 100) for x, y in LINE], pointer_id=next_pointer)
    wait_strokes(ipad, 2)
    wait_strokes(mac, 2)
    assert ink(ipad, BOX) > 0, "iPad 的屏幕上前一笔没有了"


def test_a_palm_drawing_when_the_pen_lands_leaves_nothing(browser, server):
    """打开了手指书写，手掌先碰到、画出了一点，笔再落下：手掌那点不留。"""
    _mac, ipad = open_pages(browser, server.port)
    ipad.evaluate("() => whiteboard.input.setFingerDraw(true)")
    fire(ipad, "down", 700, 600, "touch", 5)
    fire(ipad, "move", 710, 605, "touch", 5)
    draw(ipad, LINE)
    wait_strokes(ipad, 1)


def test_half_a_stroke_goes_away_when_its_device_is_gone(browser, server):
    """iPad 写到一半断网：Mac 上看到的那半截过一会儿收起来，不会一直留着。"""
    mac, ipad = open_pages(browser, server.port)
    mac.wait_for_function("() => __t.online()")
    fire(ipad, "down", *LINE[0])
    for x, y in LINE[1:]:
        fire(ipad, "move", x, y)
    shown = "() => [...whiteboard.renderer.liveStrokes.keys()].length"
    assert poll_page(mac, shown, timeout=5000)
    go_offline(ipad)
    mac.wait_for_function(f"() => !({shown})()", timeout=20_000)


def middle(page, dx=0, dy=0):
    """屏幕正中（再偏一点）那个点的颜色。"""
    shot = Image.open(io.BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
    k = shot.width / page.viewport_size["width"]
    return shot.getpixel((round(shot.width / 2 + dx * k), round(shot.height / 2 + dy * k)))


def like(color, want):
    return all(abs(a - b) < 40 for a, b in zip(color, want))


def shows(page, want, **at):
    for _ in range(40):
        if like(middle(page, **at), want):
            return True
        page.wait_for_timeout(100)
    return False


def test_a_photo_taken_upright_is_imported_upright(browser, server, tmp_path):
    """竖着拍的手机照片：文件里横着存，另记着要转 90 度。左上红、右上蓝，下半绿，导入后屏幕上（按宽放大，看得到上半）也是这样。"""
    photo = Image.new("RGB", (300, 400), (220, 30, 30))
    photo.paste((30, 30, 220), (150, 0, 300, 200))
    photo.paste((30, 160, 60), (0, 200, 300, 400))
    exif = Image.Exif()
    exif[0x0112] = 6
    photo.transpose(Image.Transpose.ROTATE_90).save(tmp_path / "a.jpg", exif=exif, quality=95)
    mac = open_mac(browser, server.port)
    import_image(mac, tmp_path / "a.jpg")
    mac.wait_for_function("() => __t.pagesDrawn() > 0")
    assert shows(mac, (220, 30, 30), dx=-200) and shows(mac, (30, 30, 220), dx=200)


def test_the_clear_parts_of_a_picture_are_not_black(browser, server, tmp_path):
    picture = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    picture.paste((30, 160, 60, 255), (0, 0, 60, 60))
    picture.save(tmp_path / "a.png")
    mac = open_mac(browser, server.port)
    import_image(mac, tmp_path / "a.png")
    mac.wait_for_function("() => __t.pagesDrawn() > 0")
    assert shows(mac, (255, 255, 255))
