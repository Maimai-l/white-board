"""让 pdfium 出事的几份 PDF，都是这个脚本自己拼的：python tests/fixtures/bad-pdf/make.py

* ``nested.pdf``：一层套一层的表单，每层把下一层画 10 次，共 7 层。pdfium 打开这一页时把它们全部展开，
  要几十 GB 内存（docs/backlog/033-silent-data-loss.md 的 B1）。
* ``crash.pdf``：三页，第 2 页是一张 JPEG 2000 图片，图片里有 3 个通道，PDF 写成 4 个（DeviceCMYK）。pdfium 画到它就崩溃。
* ``hang.pdf``：两页，第 2 页的底纹每隔 0.01 pt 铺一次，铺满一页要几亿次，画不完，也不占多少内存。

第 1 页和 ``crash.pdf`` 的第 3 页是好的，写着一行字。JPEG 2000 那张图是 8 × 8 的黑色方块，由 Pillow 写出：
``Image.new("RGB", (8, 8)).save(out, "JPEG2000", no_jp2=True)``。
"""

import io
from pathlib import Path

from PIL import Image

FONT = b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"
TEXT = b"BT /F1 24 Tf 60 500 Td (Hello) Tj ET"
MEDIA = b"/MediaBox[0 0 400 600]"


def stream(body, extra=b""):
    return b"<<" + extra + b"/Length %d>>\nstream\n" % len(body) + body + b"\nendstream"


def pdf(*pages, more=()):
    """``pages`` 每项是 ``(页面上的几项, 内容流)``；3 号对象是字体，``more`` 从 4 号起。"""
    first = 4 + len(more)
    kids = b" ".join(b"%d 0 R" % (first + 2 * i) for i in range(len(pages)))
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[%s]/Count %d>>" % (kids, len(pages)),
        FONT,
        *more,
    ]
    for i, (page, content) in enumerate(pages):
        objects.append(b"<</Type/Page/Parent 2 0 R/Contents %d 0 R%s%s>>" % (first + 2 * i + 1, MEDIA, page))
        objects.append(stream(content))
    out, offsets = b"%PDF-1.7\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start)


GOOD = (b"/Resources<</Font<</F1 3 0 R>>>>", TEXT)


def nested(depth=7, fan=10):
    box = b"/Type/XObject/Subtype/Form/BBox[0 0 400 600]"
    forms = [
        stream(b"/X Do " * fan, box + b"/Resources<</XObject<</X %d 0 R>>>>" % (5 + level)) for level in range(depth - 1)
    ]
    forms.append(stream(b"0 0 100 100 re f", box))
    return pdf((b"/Resources<</XObject<</X 4 0 R>>>>", b"/X Do " * fan), more=forms)


def crash():
    picture = io.BytesIO()
    Image.new("RGB", (8, 8)).save(picture, "JPEG2000", no_jp2=True)
    entry = b"/Type/XObject/Subtype/Image/Width 8/Height 8/BitsPerComponent 8/Filter/JPXDecode/ColorSpace/DeviceCMYK"
    bad = (b"/Resources<</XObject<</I 4 0 R>>>>", b"q 100 0 0 100 0 0 cm /I Do Q")
    return pdf(GOOD, bad, GOOD, more=[stream(picture.getvalue(), entry)])


def hang():
    entry = b"/Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 100 100]/XStep 0.01/YStep 0.01/Resources<<>>"
    bad = (b"/Resources<</Pattern<</P 4 0 R>>>>", b"/Pattern cs /P scn 0 0 400 600 re f")
    return pdf(GOOD, bad, more=[stream(b"0 0 1 1 re f", entry)])


if __name__ == "__main__":
    folder = Path(__file__).parent
    for make in (nested, crash, hang):
        (folder / f"{make.__name__}.pdf").write_bytes(make())
