"""导出和屏幕对得上：带压感的钢笔、荧光笔、像素橡皮擦过的笔画、粗体字
（docs/backlog/029-test-audit-1218.md 第 5 项）。

test_export_matches_screen 只用了马克笔（没有压感、不透明、没擦过）。审校让导出的钢笔不看压感、
让导出的 PDF 里文字永远不加粗，浏览器用例都放过去了。这里照旧把一张白图导入成文档板（1 像素 = 1 单位），
像用户一样写、擦，再下载 PNG 和 PDF，和屏幕截图上同一块逐像素比颜色。
"""

from __future__ import annotations

import io
import math

import pytest

from e2e.screen import count, is_white, shot
from e2e.support import open_mac, pick_pixel_eraser, wait_strokes
from e2e.test_export_dialog import EXPORT, download
from e2e.test_export_matches_screen import ORIGIN, SIZE, import_image, stroke
from e2e.test_text import SELECTION, type_at

Image = pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

# 图上的坐标，每样东西一块地方，互不挨着
PRESSED = (60, 100, 520, 180)
HIGHLIGHTED = (60, 220, 520, 320)
ERASED = (60, 360, 520, 440)


def paper(browser, server, tmp_path):
    """一块白纸的文档板，图的左上角对着画布的 ORIGIN，比例 1；返回页面和「图上坐标 → 窗口坐标」。"""
    path = tmp_path / "白纸.png"
    Image.new("RGB", SIZE, (255, 255, 255)).save(path)
    mac = open_mac(browser, server.port)
    import_image(mac, path)
    mac.evaluate(
        f"() => {{ const v = whiteboard.viewport; v.scale = 1; v.x = {ORIGIN[0]}; v.y = {ORIGIN[1]};"
        " whiteboard.renderer.requestFull(); }"
    )
    top = mac.evaluate("() => whiteboard.input.stage.getBoundingClientRect().top")
    return mac, lambda x, y: (ORIGIN[0] + x, top + ORIGIN[1] + y)


def pick(mac, name, thickest=False):
    mac.click(f'#toolbar button[aria-label="{name}"]')
    if thickest:
        mac.locator('#props [role="radiogroup"][aria-label="粗细"] [role="radio"]').last.click()


def pressed_stroke(mac, points, forces):
    """真的「笔」指针写一笔，每个点各有各的力度（CDP 的 force 就是 pointer 事件的 pressure）。"""
    cdp = mac.context.new_cdp_session(mac)
    common = {"button": "left", "clickCount": 1, "pointerType": "pen"}
    try:
        for i, ((x, y), force) in enumerate(zip(points, forces)):
            kind = "mousePressed" if i == 0 else "mouseMoved"
            cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "buttons": 1, "force": force, **common})
        x, y = points[-1]
        cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, **common})
    finally:
        cdp.detach()


def on_screen(mac, at):
    """屏幕上整张图的那一块。"""
    x, y = at(0, 0)
    return shot(mac, (x, y, x + SIZE[0], y + SIZE[1]))


def exported(mac, kind):
    """从导出对话框下载，缩放成图的原尺寸。"""
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    if kind == "PNG":
        mac.click('.export-seg button:has-text("PNG")')
    _name, body = download(mac, f"导出 {kind}")
    if kind == "PNG":
        return Image.open(io.BytesIO(body)).convert("RGB").resize(SIZE, Image.BOX)
    pdf = pdfium.PdfDocument(body)
    try:
        page = pdf[0]
        bitmap = page.render(scale=1)
        image = bitmap.to_pil().convert("RGB").copy()
        bitmap.close()
        page.close()
    finally:
        pdf.close()
    assert image.size == SIZE
    return image


def differs(a, b, box):
    """``box`` 里颜色明显不一样的像素，占有墨迹的像素（两张图取并集）的比例。"""
    a, b = a.crop(box).tobytes(), b.crop(box).tobytes()
    inked = wrong = 0
    for i in range(0, len(a), 3):
        p, q = a[i : i + 3], b[i : i + 3]
        if min(p) > 235 and min(q) > 235:
            continue
        inked += 1
        wrong += max(abs(x - y) for x, y in zip(p, q)) > 90
    assert inked > 500, box
    return wrong / inked


@pytest.fixture
def written(browser, server, tmp_path):
    mac, at = paper(browser, server, tmp_path)
    pick(mac, "钢笔", thickest=True)
    # 从很轻压到很重再抬起来：线从细变粗再变细
    count_ = 41
    points = [at(80 + 10 * i, 140 + (6 if i % 8 < 4 else -6)) for i in range(count_)]
    forces = [0.01 + 0.8 * (1 - abs(i - 20) / 20) ** 2 for i in range(count_)]
    pressed_stroke(mac, points, forces)
    wait_strokes(mac, 1)
    # 一条黑线，荧光笔横着盖在上面来回涂：底下的黑线照样是黑的，涂了几遍的地方变深
    pick(mac, "马克笔")
    stroke(mac, [at(280, 230), at(290, 310)])
    pick(mac, "荧光笔")
    stroke(mac, [at(100, 260), at(480, 262), at(110, 280), at(470, 284)])
    # 一条粗线，像素橡皮竖着擦断两处
    pick(mac, "马克笔", thickest=True)
    stroke(mac, [at(80, 400), at(500, 404)])
    wait_strokes(mac, 4)
    pick_pixel_eraser(mac)
    stroke(mac, [at(200, 370), at(206, 430)])
    stroke(mac, [at(360, 370), at(350, 430)])
    mac.wait_for_function("() => whiteboard.state.strokes.some((s) => (s.m || []).length > 0)")
    pick(mac, "钢笔")
    mac.mouse.move(*at(700, 560))  # 橡皮的圆圈、悬停提示都不留在图上
    return mac, on_screen(mac, at)


@pytest.mark.parametrize("kind", ["PNG", "PDF"])
def test_the_export_draws_pens_like_the_screen_does(written, kind):
    mac, screen = written
    # 屏幕上本身是对的：压得重的地方粗，擦掉的地方露出白纸
    thin = count(screen.crop((90, 100, 130, 180)))
    thick = count(screen.crop((260, 100, 300, 180)))
    assert thick > thin * 2, (thin, thick)
    gap = screen.crop((195, 380, 210, 425))
    assert count(gap, is_white) > 0.6 * gap.width * gap.height

    image = exported(mac, kind)
    result = {
        "带压感的钢笔": differs(image, screen, PRESSED),
        "荧光笔": differs(image, screen, HIGHLIGHTED),
        "擦过的笔画": differs(image, screen, ERASED),
    }
    assert max(result.values()) < 0.06, result


@pytest.mark.parametrize("kind", ["PNG", "PDF"])
def test_a_circle_drawn_fast_keeps_its_outermost_ink(browser, server, tmp_path, kind):
    """写得很快的圈，两个采样隔着几十个像素，屏幕上连成圆滑的弧，弧顶比采样点靠外。导出的图不能把弧顶裁平。"""
    mac, at = paper(browser, server, tmp_path)
    pick(mac, "钢笔")
    turn = [math.pi / 8 + i * math.pi / 4 for i in range(10)]
    pressed_stroke(mac, [at(300 + 90 * math.cos(a), 300 + 90 * math.sin(a)) for a in turn], [0.35] * len(turn))
    wait_strokes(mac, 1)
    pick(mac, "马克笔")
    mac.mouse.move(*at(700, 560))
    screen = on_screen(mac, at)
    ring = (190, 190, 410, 410)
    assert count(screen.crop(ring), lambda *rgb: min(rgb) < 160) > 500
    assert differs(exported(mac, kind), screen, ring) < 0.06


@pytest.mark.parametrize("kind", ["PNG", "PDF"])
def test_bold_text_is_bold_in_the_export(browser, server, tmp_path, kind):
    """同样的字写两行，下面那行加粗：屏幕上粗的那行墨迹更多，导出的文件里也一样多出这么多。"""
    mac, at = paper(browser, server, tmp_path)
    text = "Newton 牛顿第二定律 F = ma"
    mac.keyboard.press("t")
    type_at(mac, *at(100, 200), text)
    for _ in range(3):  # 放大几档，粗细看得更清楚
        mac.keyboard.press("Meta+Equal")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    type_at(mac, *at(100, 400), text)
    for _ in range(3):
        mac.keyboard.press("Meta+Equal")
    mac.keyboard.press("Meta+b")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    mac.wait_for_function("() => whiteboard.state.strokes.length === 2")
    screen = on_screen(mac, at)
    rows = ((90, 150, 890, 290), (90, 350, 890, 490))
    thin, bold = (count(screen.crop(row)) for row in rows)
    assert thin > 400 and bold > thin * 1.2, (thin, bold)
    image = exported(mac, kind)
    thin_out, bold_out = (count(image.crop(row)) for row in rows)
    # 粗出来的比例和屏幕上差不多
    assert bold_out / thin_out == pytest.approx(bold / thin, rel=0.15), (thin, bold, thin_out, bold_out)
