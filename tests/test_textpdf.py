"""文字框导出成 PDF 里的文字（whiteboard/textpdf.py）：排版规则和屏幕一致、字体嵌得对。

黑盒的「导出和屏幕一样」在 tests/e2e/test_text_export.py；这里管规则多的部分。
"""

from __future__ import annotations

import pathlib
import re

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
    ],
)
def test_lines_follow_the_stored_breaks_and_newlines(stroke, want):
    text = stroke["x"]
    assert [text[a:b] for a, b in textpdf.lines(stroke)] == want


def test_bold_ranges_split_a_line_into_runs():
    stroke = {"x": "牛顿第二定律", "b": [2, 4]}
    assert textpdf.runs(stroke, 0, 6) == [(0, 2, False), (2, 4, True), (4, 6, False)]
    assert textpdf.runs(stroke, 3, 5) == [(3, 4, True), (4, 5, False)]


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


def test_characters_no_font_has_are_logged(caplog):
    needs_font()
    textpdf.text_content([text_box(0, "a\U000e0100b")])  # 一个哪个字体都没有的变体选择符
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
