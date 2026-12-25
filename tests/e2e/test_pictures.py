"""白板上的图片（docs/backlog/035-paste-image.md 第 1 步）：画在哪、先后、同步、断线、导出和屏幕一致。

界面还没有，放图片走 ``__t.putPicture``（和以后的粘贴同一条路）；看的都是屏幕上的像素、下载到的文件和发出的请求。
"""

from __future__ import annotations

import base64
import io
import random
import socket
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

from PIL import Image, ImageChops  # noqa: E402
from picture_help import BLUE, GREEN, RED, YELLOW, encoded, near, quarters, turned  # noqa: E402

from e2e.screen import count, settle, shot  # noqa: E402
from e2e.support import (  # noqa: E402
    draw,
    go_offline,
    go_online,
    open_mac,
    open_pages,
    pick_pixel_eraser,
    reload,
    wait_delivered,
    wait_online,
    wait_seq,
    wait_strokes,
)
from e2e.test_mac_select import TOOL, mouse_path  # noqa: E402

pytestmark = pytest.mark.webkit

CORNERS = (RED, GREEN, BLUE, YELLOW)
GREY = (217, 217, 222)
WHERE = """(id) => { const s = __t.strokeFields(id); return s && [...__t.toWindow(s.p[0], s.p[1]), ...__t.toWindow(s.p[3], s.p[4])]; }"""


def put(page, body, x=700, y=400, width=300):
    """放一张图片，返回编号。"""
    return page.evaluate("([d, x, y, w]) => __t.putPicture(d, x, y, w)", [base64.b64encode(body).decode(), x, y, width])


def edit(page, picture_id, how, *args):
    page.evaluate("([id, how, args]) => __t.editPicture(id, how, ...args)", [picture_id, how, list(args)])


def where(page, picture_id):
    """图片外框在窗口上的位置 (x0, y0, x1, y1)。"""
    page.wait_for_function(WHERE, arg=picture_id)
    return page.evaluate(WHERE, picture_id)


def corners(page, box):
    """框里四个角附近的颜色：左上、右上、左下、右下。"""
    image = shot(page)
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) / 8, (y1 - y0) / 8
    return [image.getpixel((round(x), round(y))) for y in (y0 + dy, y1 - dy) for x in (x0 + dx, x1 - dx)]


def shows(page, picture_id, colors=CORNERS, timeout=8000):
    """等到屏幕上这张图的四个角是这几种颜色，返回外框。"""
    box = where(page, picture_id)
    for _ in range(max(1, timeout // 200)):
        seen = corners(page, box)
        if all(near(got, want) for got, want in zip(seen, colors)):
            return box
        page.wait_for_timeout(200)
    raise AssertionError(f"四个角是 {seen}，应该是 {colors}")


def uploads(page):
    """记下这一页发出的上传图片的请求。"""
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" and "/api/pictures" in r.url else None)
    return sent


def line(page, y, x0=500, x1=900):
    draw(page, [(x0 + (x1 - x0) * i / 20, y) for i in range(21)], "mouse")


def marker(page):
    """拿起黑色的马克笔。"""
    page.click('#toolbar [aria-label^="马克笔"]')
    page.click('#props .swatch[aria-label="黑色"]')


def black(r, g, b):
    return r + g + b < 160


def until(page, check, timeout=15000):
    """等 Python 这边的条件成立，页面照常跑。"""
    for _ in range(timeout // 100):
        if value := check():
            return value
        page.wait_for_timeout(100)
    raise AssertionError("等不到")


def stored(server):
    return server.hub.store.pictures.names()


# ---------------------------------------------------------------- 两台设备、重启


def test_a_picture_shows_on_every_device_and_after_a_restart(browser, make_server):
    server = make_server()
    mac, ipad = open_pages(browser, server.port)
    picture = put(mac, encoded(quarters()))
    x0, y0, x1, y1 = shows(mac, picture)
    assert abs((x1 - x0) - 300) < 2 and abs((y1 - y0) - 150) < 2
    shows(ipad, picture)
    # 转一下、裁掉原来的左边一半（现在在上面），另一台跟着变
    edit(mac, picture, "turnPicture")
    shows(ipad, picture, (BLUE, RED, YELLOW, GREEN))
    p = mac.evaluate("(id) => __t.strokeFields(id).p", picture)
    edit(mac, picture, "dragEdge", 1, (p[1] + p[4]) / 2)
    for page in (mac, ipad):
        shows(page, picture, (YELLOW, GREEN, YELLOW, GREEN))
    # 撤销两步回到原样
    mac.keyboard.press("Meta+z")
    mac.keyboard.press("Meta+z")
    shows(ipad, picture)

    wait_delivered(mac)
    port = server.port
    server.save_now()
    server.stop()
    make_server(port=port)
    fresh = open_mac(browser, port)
    shows(fresh, picture)


def test_deleting_and_undoing_a_picture(browser, server):
    mac, ipad = open_pages(browser, server.port)
    picture = put(mac, encoded(quarters()))
    box = shows(ipad, picture)
    mac.evaluate("(id) => __t.removeStrokes([id])", picture)
    wait_strokes(ipad, 0)
    assert not any(near(got, want) for got, want in zip(corners(ipad, box), CORNERS))
    mac.keyboard.press("Meta+z")
    shows(ipad, picture)
    shows(mac, picture)


@pytest.mark.parametrize("how", ["JPEG exif", "JPEG xmp", "PNG exif", "PNG xmp", "WEBP exif", "WEBP xmp"])
def test_a_picture_with_its_turn_written_beside_it_is_upright_everywhere(browser, server, how):
    """方向写在 EXIF 或者 XMP 里，各种格式：两台都是正的，没有压扁，导出也一样。"""
    mac, ipad = open_pages(browser, server.port)
    picture = put(mac, turned(how), width=150)
    for page in (mac, ipad):
        x0, y0, x1, y1 = shows(page, picture, (BLUE, RED, YELLOW, GREEN))
        assert abs((x1 - x0) * 2 - (y1 - y0)) < 3, "转过来以后高是宽的两倍"
    wait_delivered(mac)
    until(mac, lambda: stored(server))
    box = (x0 - 20, y0 - 20, x1 + 20, y1 + 20)
    at = exported(mac, box, "png")
    dx, dy = (x1 - x0) / 8, (y1 - y0) / 8
    seen = [at(x, y) for y in (y0 + dy, y1 - dy) for x in (x0 + dx, x1 - dx)]
    assert all(near(got, want) for got, want in zip(seen, (BLUE, RED, YELLOW, GREEN))), seen


def test_a_picture_the_server_measures_differently_is_put_right(browser, server, monkeypatch):
    """万一这台量的大小和服务端的不一样：传上去以后改成服务端的，位置不变，不多出一步撤销。"""
    mac, ipad = open_pages(browser, server.port)
    pictures = server.hub.store.pictures
    add = pictures.add
    monkeypatch.setattr(pictures, "add", lambda *args: {**add(*args), "width": 100, "height": 400})
    picture = put(mac, encoded(quarters()))
    x, y = mac.evaluate("() => __t.toBoard(700, 400)")
    for page in (mac, ipad):
        page.wait_for_function("(id) => String(__t.strokeFields(id)?.size) === '100,400'", arg=picture)
        x0, y0, _, x1, y1, _ = page.evaluate("(id) => __t.strokeFields(id).p", picture)
        assert abs((x1 - x0) * 4 - (y1 - y0)) < 1
        assert abs((x0 + x1) / 2 - x) < 1 and abs((y0 + y1) / 2 - y) < 1
    mac.keyboard.press("Meta+z")
    wait_strokes(ipad, 0)


def test_undoing_does_not_bring_a_wrong_size_back(browser, server, monkeypatch):
    """放上去时量错的大小已经改正，撤销那之前的一步：退回的是外框，不是错的大小。"""
    mac, ipad = open_pages(browser, server.port)
    pictures = server.hub.store.pictures
    add = pictures.add
    monkeypatch.setattr(pictures, "add", lambda *args: {**add(*args), "width": 200, "height": 400})
    go_offline(mac)
    picture = put(mac, encoded(quarters()))
    edit(mac, picture, "dragCorner", 2, 500, 500)
    go_online(mac)
    right = "(id) => String(__t.strokeFields(id)?.size) === '200,400'"
    ipad.wait_for_function(right, arg=picture)
    dragged = ipad.evaluate("(id) => String(__t.strokeFields(id).p)", picture)
    mac.keyboard.press("Meta+z")
    ipad.wait_for_function("([id, p]) => String(__t.strokeFields(id).p) !== p", arg=[picture, dragged])
    wait_delivered(mac)
    for page in (mac, ipad):
        page.wait_for_function(right, arg=picture)
        x0, y0, _, x1, y1, _ = page.evaluate("(id) => __t.strokeFields(id).p", picture)
        assert abs((x1 - x0) * 2 - (y1 - y0)) < 1


def test_dragging_the_edge_of_a_very_thin_picture_past_the_other_edge(browser, server):
    """已经薄到不能再薄，拖过头也还是那么薄。以前算出负的裁剪，服务端不收，这一步就没了。"""
    mac, ipad = open_pages(browser, server.port)
    picture = put(mac, encoded(quarters(385, 6)), width=7 * mac.evaluate("() => __t.scale()"))
    wait_strokes(ipad, 1)
    fields = "(id) => { const { p, crop } = __t.strokeFields(id); return [p, crop]; }"
    placed = mac.evaluate(fields, picture)
    go_offline(mac)  # 看这一下算出来的，不是服务端退回来的
    edit(mac, picture, "dragEdge", 1, placed[0][4] + 0.1)
    p, crop = mac.evaluate(fields, picture)
    assert min(crop or [0]) >= 0, f"裁剪是负的：{crop}"
    assert [round(v, 3) for v in p] == [round(v, 3) for v in placed[0]]
    go_online(mac)


def test_a_picture_that_is_not_there_is_not_waited_for_again(browser, server):
    """有一张取不到：换白板、更新缩略图前会等图片到齐，已经失败过的不再等到时限。"""
    mac = open_mac(browser, server.port)
    mac.route("**/api/pictures/*", lambda route: route.fulfill(status=404))
    ready = """async () => {
      const { pictureFiles } = await import(new URL("/inksync/picture-files.js", location.href).href);
      return pictureFiles.ready(["0".repeat(40)], 300, 1e9);
    }"""
    mac.set_default_timeout(10000)
    for _ in range(2):  # 第一次等到它失败为止，第二次马上就有结果
        assert (
            mac.evaluate(f"() => Promise.race([({ready})(), new Promise((r) => setTimeout(r, 8000, 'late'))])") is False
        )


# ---------------------------------------------------------------- 先后


def test_pictures_stay_below_the_ink_however_the_screen_is_repainted(browser, server):
    """先写的笔迹也在图片上面，后放的图片盖住先放的；擦掉旁边的一笔、滚动、拖走再拖回来都不变。"""
    mac = open_mac(browser, server.port)
    marker(mac)
    line(mac, 380)
    wait_strokes(mac, 1)
    first = put(mac, encoded(quarters(colors=(RED,) * 4)), 700, 400, 300)
    second = put(mac, encoded(quarters(200, 200, colors=(BLUE,) * 4)), 700, 400, 100)
    shows(mac, first, (RED,) * 4)
    shows(mac, second, (BLUE,) * 4)
    row = (520, 374, 880, 386)

    def right(image):
        middle = [image.getpixel((x, 6)) for x in range(20, 340, 10)]
        assert all(black(*pixel) for pixel in middle), "笔迹被图片盖住了"

    whole = (500, 300, 900, 500)
    mac.evaluate("() => __t.lookAt(...__t.toBoard(600, 400))")  # 整屏重画一遍作对照
    mac.evaluate("() => __t.lookAt(...__t.toBoard(600, 400))")
    before = shot(mac, whole)
    right(shot(mac, row))

    # 写一笔再整笔擦掉：只补那一块
    line(mac, 440)
    wait_strokes(mac, 4)
    mac.click('#toolbar [aria-label^="橡皮"]')
    draw(mac, [(890, 420 + 4 * i) for i in range(11)], "mouse")
    wait_strokes(mac, 3)
    assert ImageChops.difference(shot(mac, whole), before).getbbox() is None

    # 滚出去再滚回来：露出来的边是补画的
    mac.mouse.move(600, 600)
    for step in (300, 300, -300, -300):
        mac.mouse.wheel(0, step)
        settle(mac)
    difference = ImageChops.difference(shot(mac, whole), before)
    assert max(high for _, high in difference.getextrema()) <= 24, "补画的和原来不一样"
    right(shot(mac, row))


def test_ink_stays_on_top_while_a_picture_is_dragged(browser, server):
    mac, ipad = open_pages(browser, server.port)
    marker(mac)
    line(mac, 380)
    picture = put(mac, encoded(quarters(colors=(RED,) * 4)))
    shows(mac, picture, (RED,) * 4)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(700, 440)
    mac.mouse.move(700, 440)
    mac.mouse.down()
    mac.mouse.move(720, 450, steps=4)
    mac.mouse.move(740, 460, steps=4)
    held = shot(mac, (500, 300, 900, 540))  # 还没松手；取样避开选中的虚线框
    assert all(black(*held.getpixel((x, 80))) for x in range(30, 380, 20)), "拖的时候笔迹被图片盖住了"
    assert near(held.getpixel((380, 120)), RED), "图片没有跟着走"
    mac.mouse.up()
    x0, _, x1, _ = shows(ipad, picture, (RED,) * 4)
    assert x1 > x0


def test_erasing_ink_on_a_picture_shows_the_picture_again(browser, server):
    """像素橡皮擦掉写在图片上的笔迹：露出来的是图片，不是白纸。"""
    mac, ipad = open_pages(browser, server.port)
    picture = put(mac, encoded(quarters(colors=(RED,) * 4)))
    shows(mac, picture, (RED,) * 4)
    marker(mac)
    line(mac, 400, 600, 800)
    pick_pixel_eraser(mac)
    draw(mac, [(700, 370 + i * 6) for i in range(11)], "mouse")
    wait_delivered(mac)
    wait_seq(mac, ipad)
    for page in (mac, ipad):
        x0, y0, x1, y1 = where(page, picture)
        image = shot(page, (x0, y0, x1, y1))
        assert count(image, lambda r, g, b: min(r, g, b) > 200) == 0, "擦过的地方露出了白纸"
        assert near(image.getpixel((round((x1 - x0) / 2), round((y1 - y0) / 2))), RED)
        assert count(image, black) > 100, "没擦的笔迹还在"
        assert count(image, lambda r, g, b: g > 70 and b > 70) == 0, "擦过的边上有一圈浅色"


# ---------------------------------------------------------------- 文件还没到、断线


def test_a_grey_box_waits_for_the_file_and_changes_by_itself(browser, server):
    """内容先到、文件后到：另一台先画同样大小的灰框，到了自动换上。"""
    mac, ipad = open_pages(browser, server.port)
    held = []
    mac.route("**/api/pictures?*", lambda route: held.append(route))
    picture = put(mac, encoded(quarters()))
    shows(mac, picture)  # 这台自己选的图，不等服务端
    box = shows(ipad, picture, (GREY,) * 4)
    assert near(shot(ipad).getpixel((round(box[0] + 1.5), round(box[1] + 1.5))), GREY, 8)
    until(mac, lambda: held)
    held[0].continue_()
    shows(ipad, picture)
    shows(mac, picture)


def test_a_file_that_arrives_half_or_not_at_all_is_sent_again(browser, server):
    mac, ipad = open_pages(browser, server.port)
    body = encoded(quarters())
    seen = []

    def lossy(route):
        seen.append(route)
        if len(seen) == 1:
            route.continue_(post_data=body[:-20])
        elif len(seen) == 2:
            route.abort()
        else:
            route.continue_()

    mac.route("**/api/pictures?*", lossy)
    picture = put(mac, body)
    shows(ipad, picture, timeout=20000)
    assert len(seen) == 3


def test_a_picture_put_down_while_offline_is_sent_later(browser, server):
    mac, ipad = open_pages(browser, server.port)
    go_offline(mac)
    picture = put(mac, encoded(quarters()))
    shows(mac, picture)
    go_online(mac)
    shows(ipad, picture)


@pytest.mark.parametrize("since", ["deleted", "changed"])
def test_a_chosen_file_that_is_gone_by_the_time_it_is_sent(browser, server, tmp_path, since):
    """断线时从文件里选的一张，连上之前文件删了、改了：传的是选的那时候的样子。"""
    mac, ipad = open_pages(browser, server.port)
    chosen = tmp_path / "shot.png"
    chosen.write_bytes(encoded(quarters()))
    mac.evaluate(
        "() => document.body.append(Object.assign(document.createElement('input'), { type: 'file', id: 'choose' }))"
    )
    go_offline(mac)
    mac.set_input_files("#choose", str(chosen))
    picture = mac.evaluate("() => __t.putPictureFile(document.querySelector('#choose').files[0], 700, 400, 300)")
    mac.evaluate("() => document.querySelector('#choose').remove()")
    if since == "deleted":
        chosen.unlink()
    else:
        chosen.write_bytes(encoded(quarters(500, 300)) + b"x")
    go_online(mac)
    shows(ipad, picture, timeout=15000)


@contextmanager
def slow_network(port, rate):
    """服务端前面的一段网：浏览器连 ``.port``，``.slow`` 设上以后发过来的每秒只收 ``rate`` 字节。

    不用浏览器自带的限速：只有 Chromium 有，而 iPad 上是 WebKit。
    """
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)  # 收得慢时浏览器那头很快就写不动
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    net = SimpleNamespace(port=listener.getsockname()[1], slow=threading.Event())
    ends = []

    def carry(source, target, up):
        try:
            while data := source.recv(65536):
                target.sendall(data)
                if up and net.slow.is_set():
                    time.sleep(len(data) / rate)
        except OSError:
            pass  # 有一头断开了，下面把另一头也关上
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # 已经关了

    def answer():
        while True:
            try:
                near_end, _ = listener.accept()
            except OSError:
                return  # 测试做完，关掉了
            far_end = socket.create_connection(("127.0.0.1", port))
            ends.extend((near_end, far_end))
            threading.Thread(target=carry, args=(near_end, far_end, True), daemon=True).start()
            threading.Thread(target=carry, args=(far_end, near_end, False), daemon=True).start()

    threading.Thread(target=answer, daemon=True).start()
    try:
        yield net
    finally:
        listener.close()
        for end in ends:
            end.close()


def test_a_large_picture_on_a_slow_network_is_sent_in_one_go(browser, server):
    """总共要传很久，可是一直在传：不能到点就掐断从头再来，那样永远传不完。"""
    # 14 MB：系统的发送缓冲区能装下 4 MB，图片小了浏览器一下就报全部传出，看不出是不是一直在传
    noise = Image.frombytes("RGB", (2400, 2000), random.Random(1).randbytes(2400 * 2000 * 3))
    with slow_network(server.port, rate=2_000_000) as net:
        mac = open_mac(browser, net.port)
        sent = uploads(mac)
        mac.evaluate("() => __t.giveUpUploadsAfter(4000)")  # 一共要传七秒多
        net.slow.set()
        put(mac, encoded(noise, compress_level=1))
        until(mac, lambda: stored(server), timeout=30000)
        assert len(sent) == 1, f"传了 {len(sent)} 次"


def test_a_picture_put_down_offline_survives_closing_the_page(browser, server):
    """断线时放的图片，文件和操作都记在这台设备上：关掉页面，下次打开时接着传。"""
    mac, ipad = open_pages(browser, server.port)
    context = mac.context
    go_offline(mac)
    picture = put(mac, encoded(quarters()))
    shows(mac, picture)
    mac.close()
    context.set_offline(False)
    again = context.new_page()
    sent = uploads(again)
    again.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(again)
    shows(again, picture)
    shows(ipad, picture)
    assert len(sent) == 1
    # 传到了就不再留着、不再传
    wait_delivered(again)
    until(again, lambda: stored(server))
    reload(again)
    shows(again, picture)
    settle(again)
    assert len(sent) == 1


def test_a_picture_that_cannot_be_read_stays_a_grey_box(browser, make_server):
    """文件在 Mac 上坏了：画灰框，别的照常。"""
    server = make_server()
    mac = open_mac(browser, server.port)
    picture = put(mac, encoded(quarters()))
    until(mac, lambda: stored(server))
    wait_delivered(mac)
    mac.close()
    [path] = stored(server).values()
    port = server.port
    server.save_now()
    server.stop()
    path.write_bytes(b"\x89PNG\r\n\x1a\nbroken")
    make_server(port=port)
    other = open_mac(browser, port)
    shows(other, picture, (GREY,) * 4)
    draw(other, [(300, 600), (400, 620), (450, 600)], "mouse")
    wait_strokes(other, 2)


def test_a_large_photo_is_sent_whole_and_fetched_small(browser, server):
    mac, ipad = open_pages(browser, server.port)
    asked = []
    ipad.on("response", lambda r: asked.append(r) if "/api/pictures/" in r.url else None)
    body = encoded(quarters(8000, 4000), "JPEG", quality=70)
    picture = put(mac, body)
    shows(mac, picture)
    shows(ipad, picture)
    [path] = stored(server).values()
    assert path.read_bytes() == body, "原图完整地留着"
    good = [r for r in asked if r.ok]
    sizes = [Image.open(io.BytesIO(r.body())).size for r in good]
    assert sizes and max(max(size) for size in sizes) <= 1280, f"屏幕上只有三百多个点宽，取了 {sizes}"


# ---------------------------------------------------------------- 导出、缩略图


def exported(page, box, fmt):
    """导出窗口上 ``box`` 这一块，返回图和比例（每个窗口像素几个点）。"""
    x0, y0, x1, y1 = [
        *page.evaluate("([x, y]) => __t.toBoard(x, y)", box[:2]),
        *page.evaluate("([x, y]) => __t.toBoard(x, y)", box[2:]),
    ]
    w, h = x1 - x0, y1 - y0
    frame = {"x": x0, "y": y0, "w": w, "h": h, "paper": [w + 72, h + 72], "margin": 36}
    options = {"format": fmt, "frames": [frame], "background": False}
    if fmt == "png":
        options |= {"dpi": 144, "select": [0]}
    board = page.evaluate("() => __t.board().id")
    origin = page.evaluate("() => location.origin")
    answer = page.request.post(f"{origin}/api/export/{board}", data=options, headers={"Origin": origin})
    assert answer.ok, answer.text()
    if fmt == "png":
        image = Image.open(io.BytesIO(answer.body())).convert("RGBA")
        paper = Image.new("RGBA", image.size, "white")
        paper.alpha_composite(image)
        image = paper.convert("RGB")
    else:
        image = pdfium.PdfDocument(answer.body())[0].render(scale=2).to_pil().convert("RGB")
    k = 2 * w / (box[2] - box[0])
    return lambda x, y: image.getpixel((round(72 + (x - box[0]) * k), round(72 + (y - box[1]) * k)))


@pytest.mark.parametrize("fmt", ["png", "pdf"])
def test_the_export_looks_like_the_screen(browser, server, fmt):
    mac = open_mac(browser, server.port)
    marker(mac)
    line(mac, 380)
    first = put(mac, encoded(quarters()), 640, 400, 260)
    second = put(mac, encoded(quarters(300, 500), "JPEG", quality=95), 800, 420, 120)
    edit(mac, first, "turnPicture", 3)
    p = mac.evaluate("(id) => __t.strokeFields(id).p", second)
    edit(mac, second, "dragEdge", 0, p[0] + (p[3] - p[0]) * 0.3)
    edit(mac, second, "dragEdge", 3, p[4] + (p[4] - p[1]) * 0.4)
    wait_delivered(mac)
    until(mac, lambda: len(stored(server)) == 2)
    shows(mac, first, (GREEN, YELLOW, RED, BLUE))
    box = (480, 240, 920, 640)
    at = exported(mac, box, fmt)
    screen = shot(mac, box)
    wrong = total = 0
    for x in range(486, 915, 6):
        for y in range(246, 635, 6):
            here = screen.getpixel((x - box[0], y - box[1]))
            around = [
                screen.getpixel((x - box[0] + dx, y - box[1] + dy)) for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3))
            ]
            if any(not near(here, one, 12) for one in around):
                continue  # 边上：抗锯齿和差半个像素
            if min(here) > 200:
                here = (255, 255, 255)  # 屏幕上有网格，导出时没要背景
            total += 1
            wrong += not near(at(x, y), here, 40)
    assert total > 2000 and wrong == 0, f"{total} 个点里有 {wrong} 个和屏幕不一样"


def test_a_picture_across_two_pages_shows_only_on_its_own(browser, server, tmp_path):
    """文档板：图片横在页缝上，只画在中间落在的那一页里；页外和下一页上都没有。"""
    from e2e.test_documents import open_doc_board

    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    for _ in range(2):
        writer.add_blank_page(500, 300)
    path = tmp_path / "two.pdf"
    writer.write(str(path))
    mac = open_mac(browser, server.port)
    open_doc_board(mac, path)
    mac.wait_for_function("() => __t.sheets().length === 2")
    # 两页都看得见：第二页的上沿在画面中间
    mac.evaluate("() => { const s = __t.sheets(); __t.lookAt(s[1].x + 250, s[1].y - 12, 1); }")
    settle(mac)
    left, second = mac.evaluate("() => { const s = __t.sheets()[1]; return __t.toWindow(s.x, s.y); }")
    gap = second - 24
    picture = put(mac, encoded(quarters(200, 200, colors=(RED,) * 4)), left + 40, gap - 20, 200)
    where(mac, picture)
    for _ in range(40):
        image = shot(mac)
        if near(image.getpixel((round(left + 60), round(gap - 40))), RED):
            break
        mac.wait_for_timeout(200)

    def red(x, y):
        return near(image.getpixel((round(x), round(y))), RED)

    assert red(left + 60, gap - 40) and red(left + 60, gap - 4)
    assert not red(left + 60, gap + 12), "画到页缝里了"
    assert not red(left + 60, second + 20), "画到下一页上了"
    assert not red(left - 30, gap - 40), "画到页外了"


def test_the_thumbnail_in_the_library_shows_the_picture(browser, server):
    """白板库里的缩略图画的是图片，不是灰框。"""
    mac = open_mac(browser, server.port)
    put(mac, encoded(quarters(colors=(RED,) * 4)))
    wait_delivered(mac)
    board = mac.evaluate("() => __t.board().id")
    origin = mac.evaluate("() => location.origin")

    def red_thumb():
        answer = mac.request.get(f"{origin}/api/thumb/{board}")
        if not answer.ok:
            return False
        image = Image.open(io.BytesIO(answer.body())).convert("RGB")
        assert count(image, lambda r, g, b: near((r, g, b), GREY, 2)) < 50, "缩略图里是灰框"
        return count(image, lambda r, g, b: near((r, g, b), RED)) > 500

    mac.click('button[aria-label="白板库"]')
    until(mac, red_thumb)
