"""几页共用一份资源时只导出一页：要的一点不少，没选的页的内容一点不带。

Mac 的导出和 iPad 上的（``-p tests.kernel_export``）都跑。
"""

from __future__ import annotations

import io

import pypdf
import pypdfium2 as pdfium
import pytest
from PIL import ImageChops

from whiteboard import docs

FONTS = b"/Font<</F1 90 0 R>>"
OWN = b"/Resources<<" + FONTS + b">>"


def text(word, y=100):
    return b"BT /F1 20 Tf 10 %d Td (%s) Tj ET" % (y, word)


def stream(entries, content):
    return b"<<%s/Length %d>>\nstream\n%s\nendstream" % (entries, len(content), content)


def form(content, resources=OWN):
    return stream(b"/Type/XObject/Subtype/Form/BBox[0 0 200 200]" + resources, content)


def stamp(resources):
    return {
        14: b"<</Type/Annot/Subtype/Stamp/Rect[0 0 200 200]/AP<</N 15 0 R>>>>",
        15: stream(b"/Subtype/Form/BBox[0 0 200 200]" + resources, b"/A Do"),
    }


def build(objects):
    out, at = bytearray(b"%PDF-1.7\n"), {}
    for number, body in objects.items():
        at[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start, count = len(out), max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % count
    for number in range(1, count):
        out += b"%010d 00000 n \n" % at[number] if number in at else b"0000000000 65535 f \n"
    return bytes(out) + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (count, start)


def two_pages(shared, first, second, more, notes=b""):
    """两页都登记着 ``shared``，第二页画的是 SECRET。"""
    page = b"<</Type/Page/Parent 2 0 R/Resources 7 0 R/Contents %d 0 R%s>>"
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Count 2/Kids[3 0 R 4 0 R]/MediaBox[0 0 200 200]>>",
        3: page % (5, notes),
        4: page % (6, b""),
        5: stream(b"", first),
        6: stream(b"", second),
        7: b"<<" + FONTS + shared + b">>",
        90: b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    }
    return build({**objects, **more})


FORMS = b"/XObject<</A 10 0 R/B 11 0 R>>"
TILES = b"/Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 200 200]/XStep 200/YStep 200" + OWN
MASK = b"/Type/XObject/Subtype/Form/Group<</S/Transparency/CS/DeviceGray>>/BBox[0 0 200 200]" + OWN
FILL = b" 0 0 200 200 re f"
CASES = {
    "forms": two_pages(FORMS, b"/A Do", b"/B Do", {10: form(text(b"hello")), 11: form(text(b"SECRET"))}),
    "pattern": two_pages(
        b"/Pattern<</P1 11 0 R>>",
        text(b"hello"),
        b"/Pattern cs /P1 scn" + FILL,
        {11: stream(TILES, text(b"SECRET"))},
    ),
    "soft-mask": two_pages(
        b"/ExtGState<</G1 12 0 R>>",
        text(b"hello"),
        b"/G1 gs" + FILL,
        {11: stream(MASK, text(b"SECRET")), 12: b"<</SMask<</S/Luminosity/G 11 0 R>>>>"},
    ),
    "form-without-resources": two_pages(
        FORMS, b"/A Do", b"/B Do", {10: form(text(b"hello"), b""), 11: form(text(b"SECRET"))}
    ),
    "form-that-lacks-a-name": two_pages(
        b"/XObject<</A 10 0 R/C 13 0 R/B 11 0 R>>",
        b"/A Do",
        b"/B Do",
        {10: form(b"/C Do", b"/Resources<</ProcSet[/PDF]>>"), 13: form(text(b"hello")), 11: form(text(b"SECRET"))},
    ),
    "note-with-the-shared-ones": two_pages(
        FORMS,
        text(b"hello"),
        b"/B Do",
        {10: form(text(b"hi")), 11: form(text(b"SECRET")), **stamp(b"/Resources 7 0 R")},
        b"/Annots[14 0 R]",
    ),
    "note-without-resources": two_pages(
        FORMS,
        text(b"hello", 20),
        b"/B Do",
        {10: form(text(b"hi")), 11: form(text(b"SECRET")), **stamp(b"")},
        b"/Annots[14 0 R]",
    ),
    **{
        f"badly-written-{name}": two_pages(
            FORMS, junk + b" /A Do", b"/B Do", {10: form(text(b"hello")), 11: form(text(b"SECRET"))}
        )
        for name, junk in {
            "number": b"--5 0 m",
            "bracket": b")",
            "hex": b"<zz> Tj",
            "words": b"true false null",
        }.items()
    },
}


def look(data, index):
    pdf = pdfium.PdfDocument(data)
    try:
        return pdf[index].render(scale=1).to_pil().convert("L")
    finally:
        pdf.close()


def everything(data):
    reader, out = pypdf.PdfReader(io.BytesIO(data)), []
    for number in range(1, reader.trailer["/Size"]):
        item = reader.get_object(pypdf.generic.IndirectObject(number, 0, reader))
        out.append(repr(item).encode())
        if hasattr(item, "get_data"):
            out.append(item.get_data())
    return b"\n".join(out)


def export_one(tmp_path, data, source, count):
    path, out = tmp_path / "a.pdf", tmp_path / "out.pdf"
    path.write_bytes(data)
    assert len(docs.probe(path)["pages"]) == count
    docs.export_pdf(path, [], out, doc={"type": "pdf", "pages": [[200, 200]], "src": [source]})
    return out.read_bytes()


@pytest.mark.parametrize("name", CASES)
def test_the_chosen_page_is_whole_and_the_other_one_is_left_out(tmp_path, name):
    made = export_one(tmp_path, CASES[name], 0, 2)
    assert not ImageChops.difference(look(CASES[name], 0), look(made, 0)).getbbox(), "选中的页和原来不一样"
    assert b"SECRET" not in everything(made)


@pytest.mark.parametrize("page", [0, 1, 2])
def test_a_page_tree_that_does_not_say_what_it_is_keeps_its_order(tmp_path, page):
    """中间一层漏写了类型：第几页还是第几页。"""
    leaf = b"<</Type/Page/Parent %d 0 R/Resources<<" + FONTS + b">>/Contents %d 0 R>>"
    data = build(
        {
            1: b"<</Type/Catalog/Pages 2 0 R>>",
            2: b"<</Type/Pages/Count 3/Kids[8 0 R 9 0 R]/MediaBox[0 0 200 200]>>",
            3: leaf % (8, 5),
            4: leaf % (8, 6),
            5: stream(b"", text(b"one")),
            6: stream(b"", text(b"two")),
            8: b"<</Count 2/Kids[3 0 R 4 0 R]/Parent 2 0 R>>",
            9: leaf % (2, 10),
            10: stream(b"", text(b"three")),
            90: b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        }
    )
    made = export_one(tmp_path, data, page, 3)
    assert pypdf.PdfReader(io.BytesIO(made)).pages[0].extract_text() == ("one", "two", "three")[page]
