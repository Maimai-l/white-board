"""文字框里的彩色表情导出后看得见、位置和大小对、搜得到（033 的 B19）。

彩色表情只有 Mac 的字体里有，由系统画。CI 的 Linux 上用画好的图代替（``pictures``），查它有没有放到该放的地方、
取出来是不是原来的字；裁剪和坐标用假的 AppKit 查（``appkit``）；最后几个测试用真的表情，只在 Mac 上跑（.wt/venv 有 pyobjc）。
"""

from __future__ import annotations

import contextlib
import io
import logging
import sys
from types import SimpleNamespace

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
# 代替的图片：四角颜色不同、中间透明、不是正方形，左边和下边都不从 0 开始，这样上下左右放错、颜色错、透明丢了都看得出来
SIZE = (80, 96)
BOX = (0.15, -0.25, 1.15, 0.95)
ADVANCE = 1.25
TOP_RIGHT, BOTTOM_LEFT, BOTTOM_RIGHT = (250, 150, 0), (0, 150, 60), (150, 0, 150)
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


def block(top_left, size=SIZE, box=BOX):
    """代替系统画的那张图。"""
    from PIL import Image

    width, height = size
    image = Image.new("RGBA", size)  # 透明的地方是黑的，和系统给的一样
    for n, color in enumerate((top_left, TOP_RIGHT, BOTTOM_LEFT, BOTTOM_RIGHT)):
        x, y = n % 2 * width // 2, n // 2 * height // 2
        image.paste((*color, 255), (x, y, x + width // 2, y + height // 2))
    image.paste((0, 0, 0, 0), (width // 4, height // 4, width * 3 // 4, height * 3 // 4))
    return emoji.Picture(ADVANCE, box, size, image.convert("RGB").tobytes(), image.getchannel("A").tobytes())


@pytest.fixture
def pictures(monkeypatch, no_flat_emoji):
    """假的系统。返回问过的。"""
    asked = []

    def picture(text, fs):
        asked.append((text, fs))
        return block(color_of(text)) if text in EMOJI else None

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


def start_of(text, fs):
    """跟在 ``text`` 后面的字从哪里开始（``text_box`` 从 40 开始，这一行没有别的字体）。"""
    return 40 + fs * textpdf.PAD_X + fs * sum(textpdf._advance(textpdf.font_chain()[0].regular, ch) for ch in text)


def baseline(fs):
    return 40 + fs * (textpdf.PAD_Y + textpdf.baseline_ratio(textpdf.font_chain()))


def assert_block(image, text, x, y, fs):
    """``text`` 的图片放在 ``x``、基线 ``y`` 上，四角的颜色对，中间透出白底。"""
    left, low, right, high = (value * fs for value in BOX)
    x0, y0, x1, y1 = x + left, y - high, x + right, y - low
    # 左上角那一块的范围
    middle = ((x0 + x1) / 2, (y0 + y1) / 2)
    assert area(image, color_of(text)) == pytest.approx((x0, y0, *middle), abs=0.6)

    def at(across, down):
        return image.getpixel((round((x0 + across * (x1 - x0)) * SCALE), round((y0 + down * (y1 - y0)) * SCALE)))

    for (across, down), color in {
        (0.1, 0.1): color_of(text),
        (0.9, 0.1): TOP_RIGHT,
        (0.1, 0.9): BOTTOM_LEFT,
        (0.9, 0.9): BOTTOM_RIGHT,
        (0.5, 0.5): (255, 255, 255),
    }.items():
        assert at(across, down) == pytest.approx(color, abs=12)


@pytest.mark.parametrize("fs", [20, 41.5, 60])
@pytest.mark.parametrize("text", EMOJI)
def test_an_emoji_is_drawn_where_it_belongs_and_reads_as_itself(tmp_path, pictures, text, fs):
    box = text_box(0, f"a{text}b", aw=1, fs=fs)
    text_out, image = read(exported(tmp_path, box))
    assert text_out == f"a{text}b"
    left = start_of("a", fs)
    for made in (image, png(box)):
        assert_block(made, text, left, baseline(fs), fs)
        # 后面的字紧跟着它
        end = left + ADVANCE * fs
        after = made.crop((round(end * SCALE), 0, made.width, made.height)).convert("L")
        assert 0 <= after.point(lambda value: 255 * (value < 100)).getbbox()[0] / SCALE < fs * 0.2


def test_a_line_of_emoji_reads_as_it_was_written(tmp_path, pictures):
    """每个表情在不同的地方，合起来取出来就是原来的一行：阅读器的搜索、复制用的就是它。"""
    line = "x".join(EMOJI)
    text, image = read(exported(tmp_path, text_box(0, line, aw=1, fs=20)))
    assert text == line
    x = start_of("", 20)
    for emoji_ in EMOJI:
        assert area(image, color_of(emoji_))[0] == pytest.approx(x + BOX[0] * 20, abs=0.6)
        x += ADVANCE * 20 + start_of("x", 20) - start_of("", 20)


def test_the_size_of_the_letters_can_be_guessed(tmp_path, pictures):
    """poppler 按叫 m 的字估计这个字体的字有多大，没有它，表情会被排到另外一行去（pdftotext 试的）。"""
    (font,) = emoji_fonts(exported(tmp_path, text_box(0, "a" + EMOJI[0], aw=1)))
    assert font["/Encoding"]["/Differences"][:2] == [0, "/m"]
    assert font["/Widths"] == [600, 1250] and "/m" in font["/CharProcs"]


def emoji_fonts(body):
    fonts = pypdf.PdfReader(io.BytesIO(body)).pages[0]["/Resources"]["/Font"].values()
    return [font.get_object() for font in fonts if font.get_object()["/Subtype"] == "/Type3"]


def images(body):
    return [image.get_object() for font in emoji_fonts(body) for image in font["/Resources"]["/XObject"].values()]


def test_the_same_emoji_is_stored_once_in_its_full_size(tmp_path, pictures):
    boxes = [text_box(0, EMOJI[0] * 20, fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((40, 80, 200))]
    (image,) = images(exported(tmp_path, *boxes))
    assert (image["/Width"], image["/Height"]) == SIZE


def test_a_size_that_is_not_whole_gets_its_own_picture(tmp_path, pictures):
    """宽度凑成整数，40.5 号的表情比 40 号的宽一点。"""
    boxes = [text_box(0, EMOJI[0], fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((40, 40.5))]
    assert len(images(exported(tmp_path, *boxes))) == 2


def test_small_letters_get_their_own_picture(tmp_path, pictures):
    """苹果的表情在小字号时比字大，几号的字就要几号的图。"""
    exported(tmp_path, *(text_box(0, EMOJI[0], fs=fs, at=(40, 40 + 100 * n)) for n, fs in enumerate((12, 18, 72))))
    assert set(pictures) == {(EMOJI[0], 12), (EMOJI[0], 18), (EMOJI[0], 72)}


def test_more_emoji_than_one_font_holds(tmp_path, monkeypatch, no_flat_emoji):
    """一个字体最多 255 个字：再多的放进第二个，每个都还是自己的颜色。"""
    line = "".join(chr(0x1F400 + n) for n in range(300))

    def color(text):
        return ((ord(text) % 16) * 16, (ord(text) // 16 % 16) * 16, 90)

    def picture(text, fs):
        return emoji.Picture(1, (0, 0, 1, 1), (1, 1), bytes(color(text)), b"\xff")

    monkeypatch.setattr(emoji, "picture", picture)
    body = exported(tmp_path, text_box(0, line, br=list(range(40, 600, 40)), fs=10))
    out, image = read(body)
    assert "".join(out.split()) == line
    assert [len(font["/CharProcs"]) for font in emoji_fonts(body)] == [256, 46]
    for n, ch in enumerate(line):
        x = 40 + 10 * textpdf.PAD_X + 10 * (n % 20) + 5
        y = baseline(10) + n // 20 * 10 * textpdf.LINE_HEIGHT - 5
        assert image.getpixel((round(x * SCALE), round(y * SCALE))) == pytest.approx(color(ch), abs=8)


def test_pages_with_other_pictures_get_other_fonts(monkeypatch, no_flat_emoji):
    """字体按名字合并（同一页的两层笔迹用一套资源）：图片不同，名字就要不同。"""
    needs_font()
    names = set()
    for color in ((10, 20, 30), (30, 20, 10)):
        monkeypatch.setattr(emoji, "picture", lambda text, fs, color=color: block(color))
        (font,) = textpdf.text_content([text_box(0, "😀")]).fonts
        names.add(font.name)
    assert len(names) == 2


def test_letters_with_a_glyph_are_never_drawn_as_a_picture(tmp_path, pictures):
    """系统的表情字体里也有数字、©：字体里有轮廓的就用轮廓。"""
    exported(tmp_path, text_box(0, "12 ab " + EMOJI[0], aw=1))
    assert [text for text, _ in pictures] == [EMOJI[0]]


def test_an_emoji_with_an_outline_uses_the_outline(tmp_path, pictures, monkeypatch):
    """主字体没有、系统的别的字体里有轮廓的（单色的符号），也用轮廓。粗体和常规各看各的。"""
    face = textpdf.font_chain()[0].regular
    asked = []

    def substitute(ch, bold):
        asked.append(ch)
        return face if bold else None

    monkeypatch.setattr(textpdf, "_substitute", substitute)
    exported(tmp_path, text_box(0, "😀", aw=1, b=[0, 2]))
    assert "😀" in asked and pictures == []
    exported(tmp_path, text_box(0, "😀😀", aw=1, b=[0, 2]))
    assert len(pictures) == 1


def test_bold_ends_before_an_emoji(tmp_path, pictures, monkeypatch):
    """没有粗体字形的字靠描边加粗，后面的字不能跟着变粗。"""
    needs_font()
    chain = [pair._replace(bold=None) for pair in textpdf.font_chain()]
    monkeypatch.setattr(textpdf, "font_chain", lambda: chain)
    line = f"l{EMOJI[0]}l"
    plain, bold = (read(exported(tmp_path, text_box(0, line, aw=1, fs=60, b=b)))[1] for b in ([], [0, 1]))
    end = round((start_of("l", 60) + ADVANCE * 60) * SCALE)

    def ink(image, left, right):
        return 255 * (right - left) * image.height - sum(
            value * count
            for value, count in enumerate(image.crop((left, 0, right, image.height)).convert("L").histogram())
        )

    start = round(start_of("", 60) * SCALE)
    middle = round(start_of("l", 60) * SCALE)
    assert ink(bold, start, middle) > 1.1 * ink(plain, start, middle)
    assert ink(bold, end, bold.width) == ink(plain, end, plain.width)


def test_each_picture_is_asked_for_once(tmp_path, pictures):
    """图片有几十 KB，问一次就记住：很多种表情反复出现时，不能每个字都让系统画一遍、各留一份。"""
    exported(tmp_path, text_box(0, "".join(EMOJI) * 30, aw=1, fs=9), text_box(0, "".join(EMOJI), fs=9, at=(40, 200)))
    assert sorted(pictures) == sorted((text, 9) for text in EMOJI)


# ------------------------------------------------------------------ 让系统画：假的 AppKit


class System:
    """假的 AppKit。画的是 ``block``：从基线下 0.2 个字到上面 0.9 个字，左右比宽度各多 0.1 个字。"""

    def __init__(self):
        self.broken = ""  # 哪一步坏了
        self.drawn = []  # 画过的字
        self.canvases = []
        self.states = 0  # 存了没有放回去的绘图状态
        self.scale = 0.0
        self.image = None

    @staticmethod
    def width(text, fs):
        """小字号时大一些，凑成整数；几个字合不成一个的，一个挨一个。"""
        return round(fs * (1 if fs >= 26 else 1.25)) * max(1, text.count("😀") + max(0, text.count("🏽") - 1))

    def module(self):
        from PIL import Image

        system = self

        class String:
            alloc = classmethod(lambda cls: cls())

            def initWithString_attributes_(self, text, attributes):
                self.text, self.fs = text, attributes["NSFont"].fs
                return self

            def size(self):
                return SimpleNamespace(width=0.0 if system.broken == "没有宽度" else system.width(self.text, self.fs))

            def drawWithRect_options_(self, rect, options):
                system.drawn.append(self.text)
                if system.broken == "空白":
                    return
                (x, y), _ = rect
                scale, fs, height = system.scale, self.fs, system.image.height
                left, right = x - 0.1 * fs, x + system.width(self.text, fs) + 0.1 * fs
                size = (round((right - left) * scale), round(1.1 * fs * scale))
                picture = block((200, 30, 60), size)
                rgba = Image.frombytes("RGB", size, picture.rgb)
                rgba.putalpha(Image.frombytes("L", size, picture.alpha))
                system.image.paste(rgba, (round(left * scale), round(height - (y + 0.9 * fs) * scale)))

        class Bitmap:
            alloc = classmethod(lambda cls: cls())
            bitmapImageRepByRetaggingWithColorSpace_ = lambda self, space: self  # noqa: E731

            def representationUsingType_properties_(self, kind, properties):
                if system.broken == "存不成图片":
                    return None
                out = io.BytesIO()
                self.image.save(out, "PNG")
                return out.getvalue()

        def bitmap(self, planes, width, height, *rest):
            system.canvases.append((width, height))
            if system.broken == "没有画布":
                return None
            self.image = Image.new("RGBA", (width, height))
            return self

        name = (
            "initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar"
            "_colorSpaceName_bytesPerRow_bitsPerPixel_"
        )
        setattr(Bitmap, name, bitmap)

        class Transform:
            transform = classmethod(lambda cls: cls())

            def scaleBy_(self, scale):
                self.scale = scale

            def concat(self):
                system.scale = self.scale

        def count(step):
            return lambda: setattr(system, "states", system.states + step)

        return SimpleNamespace(
            NSFont=SimpleNamespace(
                fontWithName_size_=lambda name, fs: None if system.broken == "没有字体" else SimpleNamespace(fs=fs)
            ),
            NSAttributedString=String,
            NSBitmapImageRep=Bitmap,
            NSGraphicsContext=SimpleNamespace(
                saveGraphicsState=count(1),
                restoreGraphicsState=count(-1),
                graphicsContextWithBitmapImageRep_=lambda bitmap: bitmap,
                setCurrentContext_=lambda bitmap: setattr(system, "image", bitmap.image),
            ),
            NSAffineTransform=Transform,
            NSColorSpace=SimpleNamespace(sRGBColorSpace=lambda: None),
            NSCalibratedRGBColorSpace="",
            NSBitmapImageFileTypePNG=4,
        )


@pytest.fixture
def appkit(monkeypatch, no_flat_emoji):
    needs_font()
    system = System()
    monkeypatch.setitem(sys.modules, "AppKit", system.module())
    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(autorelease_pool=contextlib.nullcontext))
    monkeypatch.setattr(emoji, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(
        textpdf,
        "_mac_font_for",
        lambda text, bold, fs=16: SimpleNamespace(
            fontName=lambda: "AppleColorEmoji" if max(text) > "\u2000" else "Kai"
        ),
    )
    emoji._picture.cache_clear()
    yield system
    emoji._picture.cache_clear()
    assert system.states == 0


@pytest.mark.parametrize("fs", [1, 9, 18, 36, 40.5, 400, 3999.7])
def test_the_picture_is_cut_out_where_it_was_drawn(appkit, fs):
    picture = emoji.picture("😀", fs)
    size = emoji.drawn_at(fs)
    wide = System.width("😀", size) / size
    assert picture.advance == pytest.approx(wide)
    assert picture.box == pytest.approx((-0.1, -0.2, wide + 0.1, 0.9), abs=0.02)
    # 裁剪没有切到，也没有多留
    width, height = picture.size
    assert picture.rgb[:3] == bytes((200, 30, 60)) and picture.rgb[-3:] == bytes(BOTTOM_RIGHT)
    assert picture.alpha[0] == picture.alpha[-1] == 255 and picture.alpha[(height // 2) * width + width // 2] == 0


def test_a_letter_from_another_font_is_not_a_picture(appkit, caplog):
    assert emoji.picture("é", 18) is None
    assert appkit.drawn == [] and not caplog.records


def failures(caplog):
    return [record for record in caplog.records if "画不出来" in record.getMessage()]


@pytest.mark.parametrize("broken", ["空白", "没有画布", "存不成图片", "没有字体", "没有宽度"])
def test_an_emoji_the_system_cannot_draw_leaves_the_rest(tmp_path, appkit, caplog, broken):
    """画不出来的地方空着，别的字照样在；一次导出里记一行日志，不是每个字一行。"""
    appkit.broken = broken
    box = text_box(0, "ab😀cd😀ef😀", aw=1)
    text, _ = read(exported(tmp_path, box))
    assert "".join(ch for ch in text if ch.isascii()) == "abcdef"
    (record,) = failures(caplog)
    assert "U+1F600 画不出来" in record.getMessage() and record.levelno == logging.ERROR
    # 下次导出再试：系统好了就画得出来
    appkit.broken = ""
    text, image = read(exported(tmp_path, box))
    assert text == "ab😀cd😀ef😀"
    assert area(image, (200, 30, 60))


@pytest.mark.parametrize("more", ["\u200d😀", "🏽"])
def test_thousands_of_joined_characters_need_no_huge_canvas(tmp_path, appkit, more):
    """别的设备发来的文字什么样的都有：几千个连成一个表情的，画布也不能有几百 MB。字一个都不少。"""
    many = "😀" + more * 3000
    text, _ = read(exported(tmp_path, text_box(0, f"a{many}b", aw=1)))
    assert text == f"a{many}b"
    assert appkit.canvases and max(width for width, _ in appkit.canvases) <= 2400
    assert max(map(len, appkit.drawn)) <= 40


def test_a_wide_picture_keeps_its_place(appkit):
    """画布到了上限就画小一点，放回去的位置和大小不变。"""
    picture = emoji.picture("😀" * 30, 36)
    assert picture.advance == 30
    assert picture.box == pytest.approx((-0.1, -0.2, 30.1, 0.9), abs=0.02)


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


# 各个表情占的范围（左、下、右、上，字号的倍数，原点在左边、基线上）：2026-12-23 在测试 Mac（macOS 14.5）的 WebKit
# 画布上画出来量的
ON_SCREEN = {
    ("😀", 18): (0.07, -0.16, 1.14, 0.91),
    ("🇨🇳", 18): (0.09, 0.0, 1.12, 0.75),
    ("👨\u200d👩\u200d👧", 18): (0.02, -0.21, 1.19, 0.96),
    ("1\ufe0f\u20e3", 18): (0.02, -0.21, 1.19, 0.96),
    ("❤\ufe0f", 18): (0.06, -0.18, 1.16, 0.91),
    ("😀", 36): (0.05, -0.08, 0.96, 0.83),
    ("🇨🇳", 36): (0.06, 0.06, 0.94, 0.7),
    ("👨\u200d👩\u200d👧", 36): (0.0, -0.12, 1.0, 0.88),
    ("1\ufe0f\u20e3", 36): (0.0, -0.12, 1.0, 0.88),
    ("❤\ufe0f", 36): (0.03, -0.1, 0.97, 0.84),
}
# 宽度的八成、基线上 0.35 个字的地方是什么颜色，同一张画布上取的
COLOR = {
    "😀": (255, 192, 43),
    "🇨🇳": (175, 16, 33),
    "👨\u200d👩\u200d👧": (255, 255, 255),
    "1\ufe0f\u20e3": (114, 147, 177),
    "❤\ufe0f": (250, 39, 25),
}


@pytest.mark.parametrize(("text", "fs"), ON_SCREEN)
def test_a_mac_draws_emoji_where_webkit_does(tmp_path, mac, text, fs):
    from PIL import Image, ImageChops

    box = text_box(0, f"a{text}b", aw=1, fs=fs)
    left, base = start_of("a", fs), baseline(fs)
    wide = 1.2222 if fs == 18 else 1
    for made in (read(exported(tmp_path, box))[1], png(box)):
        x0 = round(left * SCALE)
        part = made.crop((x0, 0, round((left + wide * fs) * SCALE), made.height))
        away = ImageChops.difference(part, Image.new("RGB", part.size, "white")).convert("L")
        x, top, right, bottom = away.point(lambda value: 255 * (value > 60)).getbbox()
        got = ((x0 + x) / SCALE - left, base - bottom / SCALE, (x0 + right) / SCALE - left, base - top / SCALE)
        assert [value / fs for value in got] == pytest.approx(ON_SCREEN[text, fs], abs=0.03)
        point = (round((left + 0.8 * wide * fs) * SCALE), round((base - 0.35 * fs) * SCALE))
        assert made.getpixel(point) == pytest.approx(COLOR[text], abs=16)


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
