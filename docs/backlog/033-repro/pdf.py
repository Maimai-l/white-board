"""033 里坏 PDF 的重现脚本：python docs/backlog/033-repro/pdf.py

会让进程崩掉的那一份在子进程里跑，内存限在 2.6 GB（只在 Linux 上试过）。
"""

import io
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/inksync")]

from PIL import Image  # noqa: E402

from whiteboard import docs  # noqa: E402

FONT = b"/Resources<</Font<</F1 5 0 R>>>>"


def stream(body, extra=b""):
    return b"<<" + extra + b"/Length %d>>\nstream\n" % len(body) + body + b"\nendstream"


def pdf(page, content=b"BT /F1 24 Tf 60 60 Td (Hello) Tj ET", more=()):
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/Contents 4 0 R" + page + b">>",
        stream(content),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        *more,
    ]
    out, offsets = b"%PDF-1.7\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start)


def nested(depth=7, fan=10):
    """每层把下一层画 ``fan`` 次的表单，画到最里面是 fan 的 depth 次方。"""
    box = b"/Type/XObject/Subtype/Form/BBox[0 0 400 600]"
    forms = []
    for d in range(depth - 1):
        forms.append(stream(b"/X Do " * fan, box + b"/Resources<</XObject<</X %d 0 R>>>>" % (7 + d)))
    forms.append(stream(b"0 0 100 100 re f", box))
    return pdf(b"/MediaBox[0 0 400 600]/Resources<</XObject<</X 6 0 R>>>>", b"/X Do " * fan, forms)


def red_ink(data):
    """导出后红线从哪里开始（占页宽、页高的比例），应该是 0.25、0.25。"""
    folder = Path(tempfile.mkdtemp())
    source, out = folder / "in.pdf", folder / "out.pdf"
    source.write_bytes(data)
    width, height = docs.probe(source)["pages"][0]
    points = [v for k in range(11) for v in (width * (0.25 + k * 0.05), height * 0.25, 0.5)]
    docs.export_pdf(source, [{"id": "a", "tool": "pen", "color": "#ff0000", "w": 6, "p": points, "n": 1}], str(out))
    image = Image.open(io.BytesIO(docs.render_page(out, 0, 400)[0])).convert("RGB")
    red = [(x, y) for y in range(image.height) for x in range(image.width) if is_red(image.getpixel((x, y)))]
    if not red:
        return "没有笔迹"
    return round(min(x for x, _ in red) / image.width, 2), round(min(y for _, y in red) / image.height, 2)


def is_red(pixel):
    return pixel[0] > 180 and pixel[1] < 90


if __name__ == "__main__":
    if sys.argv[1:] == ["nested"]:
        resource.setrlimit(resource.RLIMIT_AS, (2_600_000 * 1024,) * 2)
        target = Path(tempfile.mkdtemp()) / "nested.pdf"
        target.write_bytes(nested())
        docs.probe(target)
        print("打开了")
        sys.exit(0)
    print("B2 正常页面：", red_ink(pdf(b"/MediaBox[0 0 400 600]" + FONT)))
    print("B2 MediaBox 反写：", red_ink(pdf(b"/MediaBox[400 600 0 0]" + FONT)))
    print("B2 CropBox 为空：", red_ink(pdf(b"/MediaBox[0 0 400 600]/CropBox[0 0 0 0]" + FONT)))
    print("B2 CropBox 比 MediaBox 大：", red_ink(pdf(b"/MediaBox[0 0 400 600]/CropBox[-50 -50 500 700]" + FONT)))
    child = subprocess.run([sys.executable, __file__, "nested"], capture_output=True, timeout=60)
    print("B1 嵌套的表单，子进程退出码（负数是被信号打死）：", child.returncode, len(nested()), "字节")
