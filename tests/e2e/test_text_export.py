"""导出的文字和屏幕上一样，而且是真正的文字（docs/backlog/023-text-editing.md「导出」）。

像用户一样：把一张白图导入成文档板（图上 1 像素就是白板的 1 个单位，屏幕、PNG、PDF 可以逐像素对齐），
拿「文字」工具打两行字、把其中几个字加粗，再从导出对话框下载 PNG 和 PDF：字落在屏幕上的地方，
PDF 里的字能选中、能搜索（取得出原来的字）。
"""

from __future__ import annotations

import io

import pytest

from e2e.support import open_mac
from e2e.test_export_dialog import EXPORT, download
from e2e.test_export_matches_screen import ORIGIN, SCREEN_SUMS, SIZE, import_image, ink_mask, sums_of
from e2e.test_text import EDITOR, SELECTION, TEXT_MAC

Image = pytest.importorskip("PIL.Image")
ImageChops = pytest.importorskip("PIL.ImageChops")
ImageFilter = pytest.importorskip("PIL.ImageFilter")
pdfium = pytest.importorskip("pypdfium2")

LINE_1 = "牛顿第二定律 F = ma"
LINE_2 = "加速度与合力成正比"


@pytest.fixture
def typed(browser, server, tmp_path):
    path = tmp_path / "白纸.png"
    Image.new("RGB", SIZE, (255, 255, 255)).save(path)
    mac = open_mac(browser, server.port)
    import_image(mac, path)
    mac.evaluate(
        f"() => {{ const v = whiteboard.viewport; v.scale = 1; v.x = {ORIGIN[0]}; v.y = {ORIGIN[1]};"
        " whiteboard.renderer.requestFull(); }"
    )
    top = mac.evaluate("() => whiteboard.input.stage.getBoundingClientRect().top")
    mac.click(TEXT_MAC)
    mac.mouse.click(ORIGIN[0] + 100, top + ORIGIN[1] + 150)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type(LINE_1)
    mac.keyboard.press("Enter")
    mac.keyboard.type(LINE_2)
    for _ in range(4):  # 「成正比」前面的「合力」两个字和「成正比」加粗
        mac.keyboard.press("Shift+ArrowLeft")
    mac.keyboard.press("Meta+b")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    # 大一档，屏幕上的字大一些，比起来更稳
    mac.click("#ui .text-format .tf-size")
    mac.locator("#ui .text-format-menu [role=menuitemradio]").nth(3).click()
    mac.wait_for_function("() => whiteboard.state.strokes[0].fs > 30")
    mac.mouse.click(ORIGIN[0] + 800, top + ORIGIN[1] + 600)  # 取消选中
    mac.wait_for_selector(SELECTION, state="hidden")
    mac.wait_for_function(f"() => whiteboard.state.strokes[0].x === {LINE_1 + chr(10) + LINE_2!r}")
    # 换字号、取消选中之后画布在下一帧才重画：等它画完再取屏幕上的像素（CI 的机器慢时会先取到旧的）
    mac.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    screen = ink_mask(mac.evaluate(SCREEN_SUMS, [ORIGIN[0], ORIGIN[1], SIZE[0], SIZE[1]]))
    assert sum(screen) > 3000, mac.evaluate(
        "() => { const s = whiteboard.state.strokes[0]; const r = whiteboard.renderer;"
        " return { ink: 0, fs: s.fs, p: s.p, hidden: [...(r.hidden || [])], full: r.fullDirty, dirty: !!r.dirty }; }"
    ) | {"ink": sum(screen)}
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    return mac, screen


def as_image(mask):
    image = Image.new("L", SIZE)
    image.putdata([255 * v for v in mask])
    return image


def missed(a, b):
    """``a`` 的字有多少像素在 ``b`` 的字一个像素之内都找不到（按 ``a`` 的面积算）。

    字的边缘很细，屏幕（Skia）和 PDF（pdfium）栅格化时各自取整，逐像素比总有一圈对不上；
    差一个像素以内不算，字放错了地方（行距、基线、字宽不对）还是会被抓到。
    """
    a, b = as_image(a), as_image(b).filter(ImageFilter.MaxFilter(3))
    left = ImageChops.subtract(a, b)
    return sum(left.histogram()[1:]) / max(1, sum(a.histogram()[1:]))


def assert_same_text(exported, screen):
    assert missed(screen, exported) < 0.05, "屏幕上的字在导出里没有"
    assert missed(exported, screen) < 0.05, "导出里的字屏幕上没有"


def pdf_page(body):
    pdf = pdfium.PdfDocument(body)
    page = pdf[0]
    bitmap = page.render(scale=1)
    image = bitmap.to_pil().copy()
    bitmap.close()
    textpage = page.get_textpage()
    text = textpage.get_text_range()
    textpage.close()
    page.close()
    pdf.close()
    return image, text


def test_the_pdf_export_has_real_text_where_the_screen_shows_it(typed):
    mac, screen = typed
    _name, body = download(mac, "导出 PDF")
    image, text = pdf_page(body)
    flat = "".join(text.split())
    assert "".join(LINE_1.split()) in flat and LINE_2 in flat  # 能选中、能搜索
    assert image.size == SIZE
    assert_same_text(ink_mask(sums_of(image)), screen)


def test_the_png_export_draws_the_text_where_the_screen_does(typed):
    mac, screen = typed
    mac.click('.export-seg button:has-text("PNG")')
    _name, body = download(mac, "导出 PNG")
    image = Image.open(io.BytesIO(body)).convert("RGB").resize(SIZE, Image.BOX)
    assert_same_text(ink_mask(sums_of(image)), screen)
