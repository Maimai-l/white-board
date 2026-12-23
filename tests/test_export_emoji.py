"""文字框里的彩色表情导出后看得见、位置和大小对、搜得到（033 的 B19）。

彩色表情只有 Mac 的字体里有，由系统画。CI 的 Linux 上用色块代替系统画的那张图（``pictures``），查它有没有放到该放的
地方、取出来是不是原来的字；最后几个测试用真的表情，只在 Mac 上跑（.wt/venv 有 pyobjc）。
"""

from __future__ import annotations

import io
import sys

import pytest

from tests.test_textpdf import make_blank_pdf, needs_font, pdfium, pypdf, text_box
from whiteboard import docs, emoji, inkraster, textpdf

# 一个字的、带肤色的、国旗、一家三口、键帽、变体选择符、地区旗、职业加肤色
EMOJI = [
    "😀",
    "👍🏽",
    "🇨🇳",
    "👨\u200d👩\u200d👧",
    "1\ufe0f\u20e3",
    "❤\ufe0f",
    "🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
    "👩🏽\u200d💻",
]
PIXELS = 40
SCALE = 4


def color_of(text):
    """每个表情一种颜色，三个通道都拉得开。"""
    number = EMOJI.index(text) + 1
    return tuple(40 + 200 * bool(number & bit) for bit in (1, 2, 4)) if number < 7 else (40 * (number - 6), 120, 200)


@pytest.fixture
def no_flat_emoji(monkeypatch):
    """Linux 上有的字体里有单色的表情（DejaVu Sans 有 😀），会用它的轮廓；Mac 上的没有。"""
    monkeypatch.setattr(textpdf, "_substitute", lambda ch, bold: None)
    for pair in textpdf.font_chain():
        for face in filter(None, pair):
            if getattr(face, "cmap", None):
                for code in [code for code in face.cmap if code >= 0x1F000]:
                    monkeypatch.delitem(face.cmap, code)


@pytest.fixture
def pictures(monkeypatch, no_flat_emoji):
    """假的系统：每个表情是一个色块，宽 1.25 个字，从基线下面 0.25 个字到上面 1 个字。返回问过的。"""
    asked = []

    def picture(text, fs):
        asked.append((text, fs))
        if text not in EMOJI:
            return None
        rgb = bytes(color_of(text)) * PIXELS**2
        return emoji.Picture(1.25, (0, -0.25, 1.25, 1), (PIXELS, PIXELS), rgb, b"\xff" * PIXELS**2)

    monkeypatch.setattr(emoji, "picture", picture)
    return asked


def exported(tmp_path, *boxes):
    needs_font()
    path = docs.export_pdf(make_blank_pdf(tmp_path / "blank.pdf"), list(boxes), tmp_path / "out.pdf")
    return path.read_bytes()


def read(body):
    """``(取出来的字, 画出来的图)``"""
    pdf = pdfium.PdfDocument(body)
    page = pdf[0]
    textpage = page.get_textpage()
    text = textpage.get_text_range()
    image = page.render(scale=SCALE).to_pil().convert("RGB").copy()
    textpage.close()
    page.close()
    pdf.close()
    return text, image


def png(*boxes):
    from PIL import Image

    canvas = Image.new("RGBA", (500 * SCALE, 300 * SCALE), (255, 255, 255, 255))
    inkraster.paint_strokes(canvas, list(boxes), scale=SCALE)
    return canvas.convert("RGB")


def area(image, color):
    """这种颜色在图上的范围，单位是白板上的长度。"""
    from PIL import Image, ImageChops

    away = ImageChops.difference(image, Image.new("RGB", image.size, color)).convert("RGB").split()
    worst = ImageChops.lighter(ImageChops.lighter(away[0], away[1]), away[2])
    box = worst.point(lambda value: 255 * (value < 12)).getbbox()
    return box and tuple(value / SCALE for value in box)


@pytest.mark.parametrize("text", EMOJI)
def test_an_emoji_is_drawn_where_it_belongs_and_reads_as_itself(tmp_path, pictures, text):
    box = text_box(0, f"a{text}b", aw=1, fs=20)
    text_out, image = read(exported(tmp_path, box))
    assert text_out == f"a{text}b"
    left = 40 + 20 * textpdf.PAD_X + 20 * textpdf._advance(textpdf.font_chain()[0].regular, "a")
    for made in (image, png(box)):
        x0, y0, x1, y1 = area(made, color_of(text))
        assert (x1 - x0, y1 - y0) == pytest.approx((25, 25), abs=0.6)
        assert x0 == pytest.approx(left, abs=0.6)
        after = made.crop((round((x1 + 0.5) * SCALE), 0, made.width, made.height)).convert("L")
        assert 0 < after.point(lambda value: 255 * (value < 100)).getbbox()[0] / SCALE < 5, "后面的字紧跟着它"


def test_a_line_of_emoji_reads_as_it_was_written(tmp_path, pictures):
    """每个表情在不同的地方，合起来取出来就是原来的一行：阅读器的搜索、复制用的就是它。"""
    line = "x".join(EMOJI)
    text, image = read(exported(tmp_path, text_box(0, line, aw=1)))
    assert text == line
    lefts = [area(image, color_of(text))[0] for text in EMOJI]
    assert lefts == sorted(lefts) and len(set(lefts)) == len(lefts)


def test_the_size_of_the_letters_can_be_guessed(tmp_path, pictures):
    """poppler 按叫 m 的字估计这个字体的字有多大，没有它，表情会被排到另外一行去（pdftotext 试的）。"""
    (font,) = emoji_fonts(exported(tmp_path, text_box(0, "a" + EMOJI[0], aw=1)))
    assert font["/Encoding"]["/Differences"][:2] == [0, "/m"]
    assert font["/Widths"][0] == 600 and "/m" in font["/CharProcs"]


def emoji_fonts(body):
    fonts = pypdf.PdfReader(io.BytesIO(body)).pages[0]["/Resources"]["/Font"].values()
    return [font.get_object() for font in fonts if font.get_object()["/Subtype"] == "/Type3"]


def images(body):
    return [image.get_object() for font in emoji_fonts(body) for image in font["/Resources"]["/XObject"].values()]


def test_the_same_emoji_is_stored_once_in_its_full_size(tmp_path, pictures):
    boxes = [text_box(0, EMOJI[0] * 20, fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((40, 80, 200))]
    (image,) = images(exported(tmp_path, *boxes))
    assert (image["/Width"], image["/Height"]) == (PIXELS, PIXELS)


def test_a_size_that_is_not_whole_gets_its_own_picture(tmp_path, pictures):
    """宽度凑成整数，40.5 号的表情比 40 号的宽一点。"""
    boxes = [text_box(0, EMOJI[0], fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((40, 40.5))]
    assert len(images(exported(tmp_path, *boxes))) == 2


def test_small_letters_get_their_own_picture(tmp_path, pictures):
    """苹果的表情在小字号时比字大，几号的字就要几号的图。"""
    exported(tmp_path, *(text_box(0, EMOJI[0], fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((12, 18, 72))))
    assert set(pictures) == {(EMOJI[0], 12), (EMOJI[0], 18), (EMOJI[0], 72)}


def test_more_emoji_than_one_font_holds(tmp_path, monkeypatch, no_flat_emoji):
    line = "".join(chr(0x1F400 + n) for n in range(300))
    block = emoji.Picture(1, (0, 0, 1, 1), (1, 1), b"\xff\0\0", b"\xff")
    monkeypatch.setattr(emoji, "picture", lambda text, fs: block)
    body = exported(tmp_path, text_box(0, line, br=list(range(40, 600, 40)), fs=10))
    assert "".join(read(body)[0].split()) == line
    assert len(images(body)) == 300


def test_an_emoji_the_system_cannot_draw_leaves_the_rest(tmp_path, monkeypatch, caplog, no_flat_emoji):
    def fails(text, fs):
        raise RuntimeError("画不了")

    monkeypatch.setattr(emoji, "_mac_picture", fails)
    monkeypatch.setattr(emoji.sys, "platform", "darwin")
    emoji._picture.cache_clear()
    try:
        text, _ = read(exported(tmp_path, text_box(0, "ab😀cd", aw=1)))
    finally:
        emoji._picture.cache_clear()
    assert text.startswith("ab") and text.endswith("cd")
    assert "U+1F600 画不出来" in caplog.text


# ------------------------------------------------------------------ 真的表情


@pytest.fixture
def mac():
    if sys.platform != "darwin":
        pytest.skip("彩色表情只有 Mac 上有")
    pytest.importorskip("AppKit")


def colorful(image):
    """有颜色的点有多少（黑字和白底不算）。"""
    return sum(image.convert("HSV").getchannel("S").histogram()[80:])


@pytest.mark.parametrize("text", EMOJI)
@pytest.mark.parametrize("bold", [False, True])
def test_a_mac_exports_emoji(tmp_path, mac, text, bold):
    box = text_box(0, f"a{text}b", aw=1, fs=40, **({"b": [0, 99]} if bold else {}))
    text_out, image = read(exported(tmp_path, box))
    assert text_out == f"a{text}b"
    for made in (image, png(box)):
        assert colorful(made) > 40**2 * SCALE**2 * 0.05


@pytest.mark.parametrize(
    ("fs", "wide"),
    [
        (9, 1.3333),
        (13.3, 1.3534),
        (16, 1.3125),
        (18, 1.2222),
        (18.5, 1.1892),
        (25, 1.04),
        (36, 1),
        (40.5, 1.0123),
        (47.2, 0.9958),
        (100.7, 1.003),
        (160, 1),
    ],
)
def test_a_mac_draws_emoji_as_wide_as_webkit_does(mac, fs, wide):
    """右边的数是 2026-12-23 在测试 Mac（macOS 14.5）的 WebKit 画布上用 measureText 量的。"""
    for text in ("😀", "🇨🇳", "👨\u200d👩\u200d👧", "1\ufe0f\u20e3"):
        assert emoji.picture(text, fs).advance == pytest.approx(wide, abs=0.001)
    assert emoji.picture("字", fs) is emoji.picture("a\u0301", fs) is None
