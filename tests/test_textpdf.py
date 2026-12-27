"""文字框导出成 PDF 里的文字（whiteboard/textpdf.py）：排版规则和屏幕一致、字体嵌得对。

黑盒的「导出和屏幕一样」在 tests/e2e/test_text_export.py；这里管规则多的部分。
"""

from __future__ import annotations

import pathlib
import re
import sys
import time

import pytest

from whiteboard import docs, inkpdf, textpdf

pdfium = pytest.importorskip("pypdfium2")
pypdf = pytest.importorskip("pypdf")
pytest.importorskip("fontTools")

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEXT_JS = (ROOT / "packages/inksync/inksync/web/text.js").read_text(encoding="utf-8")


def text_box(x, text, at=(40, 40), width=400, fs=24, **extra):
    stroke = {"id": "t" + str(at), "tool": "text", "color": "#1c1c1e", "w": 1, "fs": fs, "x": text}
    stroke["p"] = [at[0], at[1], 0, at[0] + width, at[1] + 2 * fs, 0]
    stroke.update(extra)
    return stroke


def needs_font():
    if not textpdf.font_chain():
        pytest.skip("这台机器上没有可用的字体")


def page_text(body, index=0):
    pdf = pdfium.PdfDocument(body)
    try:
        page = pdf[index]
        textpage = page.get_textpage()
        text = textpage.get_text_range()
        textpage.close()
        page.close()
        return "".join(text.split())
    finally:
        pdf.close()


def test_layout_constants_and_fonts_match_the_screen():
    """导出和屏幕的行高、留白、粗细、字体顺序必须一样，抄错一个字就落到别的地方。"""

    def constant(name):
        m = re.search(rf"^export const {name} = ([\d.]+);", TEXT_JS, re.M)
        assert m, name
        return float(m.group(1))

    assert constant("LINE_HEIGHT") == textpdf.LINE_HEIGHT
    assert constant("PAD_X") == textpdf.PAD_X
    assert constant("PAD_Y") == textpdf.PAD_Y
    assert constant("BOLD_WEIGHT") == textpdf.BOLD_WEIGHT
    font = re.search(r"export const TEXT_FONT =\s*'([^']+)'", TEXT_JS).group(1)
    families = [name.strip().strip('"') for name in font.split(",")]
    assert families == list(textpdf.TEXT_FAMILIES) + ["sans-serif"]
    for name in ("JOINS_BEFORE", "AFTER_JOINER", "FLAG_LETTER"):  # 哪些字合成一个表情
        chars = re.search(rf"^const {name} = /\^(.+)/u;", TEXT_JS, re.M).group(1)
        chars = re.sub(r"\\u\{?([0-9a-f]+)\}?", lambda m: chr(int(m.group(1), 16)), chars)
        assert chars == getattr(textpdf, "_" + name).pattern


@pytest.mark.parametrize(
    ("stroke", "want"),
    [
        ({"x": "一二三四五六", "br": [3]}, ["一二三", "四五六"]),
        ({"x": "一二\n三四五六", "br": [5]}, ["一二", "三四", "五六"]),
        ({"x": "一二三四", "br": [3], "aw": 1}, ["一二三四"]),  # 自动宽度只认换行符
        ({"x": "一二三四", "br": [5]}, ["一二三四"]),  # 不合格的 br 当没有
        ({"x": "一二三四", "br": [2, 1]}, ["一二三四"]),
        ({"x": "", "br": []}, [""]),  # 空字也有一行
        ({"x": "一\n", "br": []}, ["一", ""]),
        ({"x": "😀二三四", "br": [3]}, ["😀二", "三四"]),  # 位置按 UTF-16 数，一个表情占两个
        ({"x": "一二三😀", "br": [3]}, ["一二三", "😀"]),
        ({"x": "一😀😀", "br": [5]}, ["一😀😀"]),  # 5 是末尾，不合格
        ({"x": "一😀二", "br": [2]}, ["一", "😀二"]),  # 落在一个表情中间：算在它前面
        ({"x": "一👍🏽二", "br": [3]}, ["一", "👍🏽二"]),
        ({"x": "👨\u200d👩\u200d👧二", "br": [3, 8]}, ["👨\u200d👩\u200d👧", "二"]),
        ({"x": "一❤\ufe0f二", "br": [2, 3]}, ["一", "❤\ufe0f", "二"]),
        ({"x": "🇨🇳🇯🇵", "br": [4]}, ["🇨🇳", "🇯🇵"]),
        ({"x": "🇨🇳🇯🇵", "br": [6]}, ["🇨🇳", "🇯🇵"]),
    ],
)
def test_lines_follow_the_stored_breaks_and_newlines(stroke, want):
    text = stroke["x"]
    assert [text[a:b] for a, b in textpdf.lines(stroke)] == want


def test_line_spacing_sets_the_rows_apart():
    """有自己的行距：行按它分开，多出来的上下平分（和 text.js 的 baselineAt 一样）；没有时是字号的 1.4 倍。"""
    needs_font()
    chain = textpdf.font_chain()

    def rows(**extra):
        return [piece.y for piece in textpdf.layout([text_box(0, "A\nB\nC", fs=10, **extra)], chain)]

    plain, ruled = rows(), rows(lh=25.5)
    assert [b - a for a, b in zip(plain, plain[1:])] == pytest.approx([14, 14])
    assert [b - a for a, b in zip(ruled, ruled[1:])] == pytest.approx([25.5, 25.5])
    assert rows(lh=9) == pytest.approx(plain)  # 比字号还小：放不下一行，照字号
    assert ruled[0] - plain[0] == pytest.approx((25.5 - 14) / 2)
    assert textpdf.bottom(text_box(0, "A\nB\nC", fs=10, lh=25.5)) == pytest.approx(40 + 3 * 25.5 + 6)


def test_bold_ranges_split_a_line_into_runs():
    stroke = {"x": "牛顿第二定律", "b": [2, 4]}
    assert textpdf.runs(stroke, 0, 6) == [(0, 2, False), (2, 4, True), (4, 6, False)]
    assert textpdf.runs(stroke, 3, 5) == [(3, 4, True), (4, 5, False)]


@pytest.mark.parametrize(
    ("text", "bold", "want"),
    [
        ("好的😀", [2, 4], ["😀"]),
        ("😀好的", [2, 4], ["好的"]),
        ("😀😃好的", [4, 5], ["好"]),
        ("👨\u200d👩\u200d👧好的", [8, 9], ["好"]),
        ("好😀的", [0, 2], ["好"]),  # 落在表情中间：算在它前面
        ("好😀的", [2, 4], ["😀的"]),
    ],
)
def test_bold_positions_count_an_emoji_as_two(text, bold, want):
    runs = textpdf.runs({"x": text, "b": bold}, 0, len(text))
    assert [text[a:b] for a, b, heavy in runs if heavy] == want
    assert "".join(text[a:b] for a, b, _ in runs) == text


HEAVY = {
    "两万个国旗字母": "🇨" * 20000,
    "两万个连接符": "👨\u200d" * 10000,
    "平常的字": "一" * 20000,
}


@pytest.mark.parametrize("text", HEAVY.values(), ids=HEAVY.keys())
def test_a_box_with_thousands_of_positions_is_laid_out_quickly(text):
    """别的设备能发来的最坏的一框：每个字后面都换行、隔一个字加粗。时间要跟着字数走，不能是它的平方。"""
    needs_font()
    length = len(text.encode("utf-16-le")) // 2
    stroke = text_box("t", text, b=list(range(length)), br=list(range(1, length)))
    began = time.process_time()
    pieces = textpdf.layout([stroke], textpdf.font_chain())
    took = time.process_time() - began
    assert "".join(piece.text for piece in pieces) == text
    assert took < 3, f"用了 {took:.1f} 秒"  # 平时不到半秒；每个位置往前数一遍的写法要一分钟以上


def test_an_emoji_built_of_several_characters_takes_the_room_of_one(monkeypatch):
    """Mac 上的彩色表情没有轮廓，导出是空白：一家三口占一个字宽，后面的字还在屏幕上的地方。"""
    needs_font()
    monkeypatch.setattr(textpdf, "_substitute", lambda ch, bold: None)
    chain = textpdf.font_chain()

    def end_of(emoji):
        pieces = textpdf.layout([text_box("t", f"a{emoji}b", aw=1)], chain)
        assert "".join(piece.text for piece in pieces) == f"a{emoji}b"
        last = pieces[-1]
        assert last.text.endswith("b")
        return last.x + sum(textpdf._advance(last.face, ch) for ch in last.text) * last.fs

    assert end_of("👨\u200d👩\u200d👧") == pytest.approx(end_of("👨"))
    assert end_of("👍🏽") == pytest.approx(end_of("👍"))


def test_the_box_grows_down_to_fit_its_lines():
    fs = 20
    stroke = text_box(0, "一\n二\n三\n四", fs=fs)  # 拖出来两个字高，四行装不下
    assert textpdf.bottom(stroke) == pytest.approx(40 + 4 * fs * 1.4 + 2 * fs * 0.3)
    roomy = text_box(0, "一", fs=fs)
    assert textpdf.bottom(roomy) == pytest.approx(40 + 2 * fs)


def test_a_page_with_text_has_searchable_text_and_one_font_per_face():
    needs_font()
    ink = inkpdf.page_ink([text_box(0, "牛顿第二定律 F = ma", b=[0, 2])], matrix=[1, 0, 0, -1, 0, 400])
    assert b"BT" in ink.content and b"Tj" in ink.content
    names = [font.name for font in ink.fonts]
    assert len(names) == len(set(names)) >= 1
    for font in ink.fonts:
        assert font.name.startswith("/WBt")
        assert len(font.program) < 400_000, "只嵌入用到的字"


def test_text_and_ink_keep_their_drawing_order():
    """后写的字压在先画的笔迹上，再后画的笔迹又压在字上：内容流按笔画的先后排。"""
    needs_font()
    line = {"id": "a", "tool": "pen", "color": "#ff0000", "w": 4, "p": [0, 0, 0.5, 100, 100, 0.5]}
    later = dict(line, id="b", color="#0000ff")
    ink = inkpdf.page_ink([line, text_box(0, "字"), later])
    content = ink.content
    red = content.index(b"1 0 0 rg")
    text = content.index(b"Tj")
    blue = content.index(b"0 0 1 rg")
    assert red < text < blue


def test_a_board_pdf_has_the_text_and_png_draws_it(tmp_path):
    needs_font()
    from PIL import Image

    from whiteboard import inkraster

    # 只用英文：CI 的单元测试机器上没有中文字体（中文的导出在 e2e 的 test_text_export.py 里查）
    strokes = [text_box(0, "Acceleration\nF = ma", br=[], fs=30)]
    path = docs.export_pdf(make_blank_pdf(tmp_path / "blank.pdf"), strokes, tmp_path / "out.pdf")
    assert page_text(path.read_bytes()) == "AccelerationF=ma"
    canvas = Image.new("RGBA", (500, 200), (255, 255, 255, 255))
    inkraster.paint_strokes(canvas, strokes)
    dark = sum(canvas.convert("L").histogram()[:100])
    assert dark > 500


def test_pages_that_share_resources_keep_their_own_text(tmp_path):
    """原件几页共用一份 /Resources 时，每页的字体子集名字不同，不会互相覆盖。"""
    needs_font()
    src = make_blank_pdf(tmp_path / "two.pdf", pages=2, shared=True)
    second = docs.layout([[595, 842], [595, 842]])[1]
    strokes = [text_box(0, "first page"), text_box(0, "other", at=(40, second["y"] + 40))]
    out = docs.export_pdf(src, strokes, tmp_path / "out.pdf")
    body = out.read_bytes()
    assert page_text(body, 0) == "firstpage"
    assert page_text(body, 1) == "other"


def tiny_font(path, chars):
    """只有这几个字的字体：每个字是一个方块。"""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def block():
        pen = TTGlyphPen(None)
        pen.moveTo((100, 0))
        for point in ((100, 700), (500, 700), (500, 0)):
            pen.lineTo(point)
        pen.closePath()
        return pen.glyph()

    names = [".notdef"] + [f"g{ord(ch):x}" for ch in chars]
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap({ord(ch): f"g{ord(ch):x}" for ch in chars})
    builder.setupGlyf({name: block() for name in names})
    builder.setupHorizontalMetrics({name: (600, 100) for name in names})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Tiny", "styleName": "Regular", "psName": "Tiny-Regular"})
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    builder.setupPost()
    builder.save(str(path))
    return textpdf.Face(str(path))


@pytest.mark.parametrize("bold", [False, True])
def test_characters_the_main_font_lacks_come_from_another_font(tmp_path, monkeypatch, caplog, bold):
    """2026-12-22 在测试 Mac 上测出来的：苹方没有 ⇒ ⊂ ✓ 和韩文，屏幕上有，导出的 PDF 和 PNG 里是空白。"""
    needs_font()
    from PIL import Image

    from whiteboard import inkraster

    main = tiny_font(tmp_path / "tiny.ttf", "a")
    monkeypatch.setattr(textpdf, "font_chain", lambda: (textpdf.FacePair(main, None),))
    # 主字体里只有 a，F = m 都要另找字体
    box = text_box(0, "aF=ma", **({"b": [0, 5]} if bold else {}))
    path = docs.export_pdf(make_blank_pdf(tmp_path / "blank.pdf"), [box], tmp_path / "out.pdf")
    assert page_text(path.read_bytes()) == "aF=ma"
    assert "没有字形" not in caplog.text

    def dark(stroke):
        canvas = Image.new("RGBA", (300, 120), (255, 255, 255, 255))
        inkraster.paint_strokes(canvas, [stroke])
        return sum(canvas.convert("L").histogram()[:100])

    assert dark(box) > dark(text_box(0, "a a")) + 30, "画出来的只有主字体里的字"


@pytest.mark.skipif(sys.platform != "darwin", reason="「预览」用的画法只有 Mac 上有")
@pytest.mark.parametrize("bold", [False, True])
def test_preview_draws_the_same_letters_as_the_picture(tmp_path, bold):
    """导出的 PDF 用系统自己的画法（「预览」）打开，和 pdfium 画的一样：现造的苹方子集两家都认。"""
    import io

    import AppKit
    from Foundation import NSData
    from PIL import Image, ImageChops

    assert "PingFang" in textpdf.font_chain()[0].regular.postscript_name(), textpdf.font_chain()
    text = "国页 Newton Ag 牛顿"
    box = text_box(0, text, fs=40, **({"b": [0, len(text)]} if bold else {}))
    path = docs.export_pdf(make_blank_pdf(tmp_path / "blank.pdf"), [box], tmp_path / "out.pdf")
    data = path.read_bytes()
    pdf = pdfium.PdfDocument(data)
    # 放大 4 倍再比：系统画小字会把笔画描粗一点，字大了这点差别就看不出来，剩下的才是字形不同
    ours = pdf[0].render(scale=4).to_pil().convert("L")
    bitmap = AppKit.NSBitmapImageRep.alloc()
    bitmap = bitmap.initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, ours.width, ours.height, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0
    )
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap))
    AppKit.NSColor.whiteColor().set()
    AppKit.NSRectFill(((0, 0), ours.size))
    picture = AppKit.NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
    picture.drawInRect_(((0, 0), ours.size))
    AppKit.NSGraphicsContext.restoreGraphicsState()
    theirs = Image.open(io.BytesIO(bytes(bitmap.TIFFRepresentation()))).convert("L")
    letters = [image.point(lambda v: 255 if v < 128 else 0) for image in (ours, theirs)]
    ink = [image.histogram()[255] for image in letters]
    differ = ImageChops.difference(*letters).histogram()[255]
    assert ink[0] > 5000 and differ < 0.1 * ink[0], (ink, differ)


def test_characters_no_font_has_are_logged(caplog):
    needs_font()
    textpdf.text_content([text_box(0, "a\U0010fffdb")])  # 私用区最后一个字，哪个字体都没有
    assert "没有字形" in caplog.text


def test_no_font_means_no_text_but_the_export_still_works(monkeypatch, caplog):
    monkeypatch.setattr(textpdf, "font_chain", lambda: ())
    ink = inkpdf.page_ink([text_box(0, "字")])
    assert ink.content == b"" and ink.fonts == []
    assert "找不到可用的字体" in caplog.text


def test_an_empty_box_writes_nothing():
    assert inkpdf.page_ink([text_box(0, "   ")]).content == b""


def make_blank_pdf(path, pages=1, shared=False):
    """几页空白 A4。``shared`` 时各页共用同一份 /Resources（真实的 PDF 常这样）。"""
    count = pages
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    resources_ref = 3 + count
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    for _ in range(count):
        resources = f"{resources_ref} 0 R" if shared else "<< >>"
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources {resources} >>".encode())
    objects.append(b"<< /ProcSet [/PDF] >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def _cid_keyed_font(path, glyphs):
    """一份按 CID 编号的 CFF 字体（苹方就是这种）：每个字一个方块，宽度各不相同；
    CID 故意和字形序号对不上（截子集后苹方的「A」是 CID 36、字形 3）。"""
    import io

    from fontTools.cffLib import FDArrayIndex, FDSelect, FontDict
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen

    def box(width):
        pen = T2CharStringPen(width + 100, None)
        pen.moveTo((50, 0))
        pen.lineTo((50 + width, 0))
        pen.lineTo((50 + width, 700))
        pen.lineTo((50, 700))
        pen.closePath()
        return pen.getCharString()

    names = [".notdef"] + [f"cid{cid:05d}" for cid, _ in glyphs.values()]
    widths = {".notdef": 300, **{f"cid{cid:05d}": width for cid, width in glyphs.values()}}
    builder = FontBuilder(1000, isTTF=False)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap({ord(ch): f"cid{cid:05d}" for ch, (cid, _) in glyphs.items()})
    builder.setupCFF("TestCID", {"FullName": "TestCID"}, {name: box(widths[name]) for name in names}, {})
    builder.setupHorizontalMetrics({name: (widths[name] + 100, 50) for name in names})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "TestCID", "styleName": "Regular"})
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    builder.setupPost()
    top = builder.font["CFF "].cff.topDictIndex[0]
    top.ROS = ("Adobe", "Identity", 0)
    top.CIDCount = 1 + max(cid for cid, _ in glyphs.values())
    private = FontDict()
    private.Private = top.Private
    private.FontMatrix = [0.001, 0, 0, 0.001, 0, 0]
    top.FDArray = FDArrayIndex()
    top.FDArray.append(private)
    top.FDSelect = FDSelect()
    top.FDSelect.format = 3
    top.FDSelect.gidArray = [0] * len(names)
    del top.Private
    buffer = io.BytesIO()
    builder.font.save(buffer)
    path.write_bytes(buffer.getvalue())
    return path


def test_a_cid_keyed_font_draws_each_letter_with_its_own_glyph(tmp_path, monkeypatch):
    """Mac 上导出的 PNG 里「Acceleration」只剩几个「A」：苹方是按 CID 编号的 CFF，截子集后 CID 和字形序号对不上，
    pdfium 画错了字（预览里看着是对的）。这里用一份同样编号的字体导出，看每个字画出来的方块宽度对不对。"""
    font = _cid_keyed_font(tmp_path / "cid.otf", {"A": (36, 100), "c": (70, 300), "e": (72, 600)})
    face = textpdf.Face(str(font))
    monkeypatch.setattr(textpdf, "font_chain", lambda: (textpdf.FacePair(face, face),))
    _check_three_boxes()


def _check_three_boxes():
    """导出「Ace」：三个方块，宽 100、300、600 单位。"""
    from PIL import Image

    from whiteboard import inkraster

    strokes = [text_box(0, "Ace", at=(10, 10), width=900, fs=100, br=[])]
    canvas = Image.new("RGBA", (1000, 200), (255, 255, 255, 255))
    inkraster.paint_strokes(canvas, strokes)
    gray = canvas.convert("L")
    # 方块中间那一行：从左往右数黑段的宽度（字号 100，方块高 0.7 em，坐在基线上）
    box = Image.eval(gray, lambda v: 255 - v).getbbox()
    assert box, "一个字都没画出来"
    row = [gray.getpixel((x, (box[1] + box[3]) // 2)) < 128 for x in range(gray.width)]
    runs, length = [], 0
    for dark in row + [False]:
        if dark:
            length += 1
        elif length:
            runs.append(length)
            length = 0
    assert len(runs) == 3, runs
    assert [round(run / 10) for run in runs] == [1, 3, 6], runs  # 方块宽 100、300、600 单位，字号 100


def test_a_font_only_the_system_can_draw_is_asked_for_its_outlines(tmp_path, monkeypatch):
    """macOS 15 起苹方的轮廓只有系统画得出来，导出曾退到冬青黑体，字宽和屏幕上不同。
    字体文件里只用字符表（里面的宽度是错的），宽度和轮廓都按系统给的。"""
    font = _cid_keyed_font(tmp_path / "ui.otf", {"A": (36, 900), "c": (70, 900), "e": (72, 900)})
    face = textpdf.SystemFace(str(font), 0, "PingFangSC-Regular")
    widths = {
        face.font.getGlyphID(name): width for name, width in (("cid00036", 100), ("cid00070", 300), ("cid00072", 600))
    }

    def outline(name, glyph_id):
        width = widths.get(glyph_id)
        if width is None:
            return 500, []
        corners = [(50, 0), (50 + width, 0), (50 + width, 700), (50, 700)]
        return width + 100, [("moveTo", (corners[0],)), *(("lineTo", (at,)) for at in corners[1:])]  # 没写明封闭

    monkeypatch.setattr(textpdf, "_system_outline", outline)
    monkeypatch.setattr(textpdf, "font_chain", lambda: (textpdf.FacePair(face, face),))
    assert textpdf._advance(face, "e") == 0.7
    _check_three_boxes()
