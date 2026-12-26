"""平时会碰到的几处小毛病（docs/backlog/033-silent-data-loss.md 的 C3 到 C5）。"""

from __future__ import annotations

import io

import pytest
from playwright.sync_api import expect

from e2e.screen import ink
from e2e.support import draw, fire, go_offline, open_mac, open_pages, wait_strokes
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
    ipad.evaluate("() => __t.writeWithFingers()")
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
    mac.wait_for_function("() => __t.othersWriting() === 1", timeout=5000)
    go_offline(ipad)
    mac.wait_for_function("() => __t.othersWriting() === 0", timeout=20_000)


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


def tall_photo(path):
    """竖着拍的手机照片：文件里横着存，另记着要转 90 度。左上红、右上蓝，下半绿。"""
    photo = Image.new("RGB", (300, 400), (220, 30, 30))
    photo.paste((30, 30, 220), (150, 0, 300, 200))
    photo.paste((30, 160, 60), (0, 200, 300, 400))
    exif = Image.Exif()
    exif[0x0112] = 6
    photo.transpose(Image.Transpose.ROTATE_90).save(path, exif=exif, quality=95)
    return path


def test_a_photo_taken_upright_is_imported_upright(browser, server, tmp_path):
    """导入后屏幕上（按宽放大，看得到上半）左上红、右上蓝。"""
    mac = open_mac(browser, server.port)
    import_image(mac, tall_photo(tmp_path / "a.jpg"))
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


def test_an_iphone_heic_photo_opens_as_a_board(browser, server, tmp_path, monkeypatch):
    """白板库里导入 iPhone 的 HEIC 照片：和 JPEG 一样建成新白板，正着放，名字是原来的文件名。"""
    sips = tmp_path / "sips"  # 冒充 macOS 自带的转换命令，别的系统上没有
    sips.write_text(
        '#!/bin/sh\nif [ "$1" = -g ]; then echo "pixelWidth: 400"; echo "pixelHeight: 300"; exit; fi\n'
        f'for last; do :; done\ncp "{tall_photo(tmp_path / "out.jpg")}" "$last"\n'
    )
    sips.chmod(0o755)
    monkeypatch.setattr("whiteboard.picturefiles.SIPS", sips)
    photo = tmp_path / "海边.heic"
    photo.write_bytes(b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + b"\0" * 40)
    mac = open_mac(browser, server.port)
    import_image(mac, photo)
    mac.wait_for_function("() => __t.pagesDrawn() > 0")
    assert shows(mac, (220, 30, 30), dx=-200) and shows(mac, (30, 30, 220), dx=200)
    expect(mac.locator("body")).to_contain_text("海边")
