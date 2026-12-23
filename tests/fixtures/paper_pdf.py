"""自己生成的「真 PDF」：像一份论文，每页两栏正文，隔页有照片（JPEG）或曲线图（矢量）。

量翻页性能（tools/pan_bench.py）和测翻页（tests/e2e/test_pdf_paging.py）用：空白页画得快、
解码也快，量不出真 PDF 的开销。内容全由固定的随机种子生成，每次一样，没有版权问题。
"""

from __future__ import annotations

import base64
import io
import random

A4 = (595.28, 841.89)
WORDS = (
    "the board keeps every stroke as vector data and draws the page below it while two devices write at once "
    "latency memory decode canvas scroll finger page image sample measure result table figure method section "
    "a of in to and is with for on by from that this between under over each first second"
).split()


def _photo(rng, width=1200, height=800):
    """一张「照片」：平滑的底色加上细密的噪点，JPEG 压缩后有几百 KB，解码不会太便宜。"""
    from PIL import Image

    small = Image.frombytes("RGB", (24, 16), rng.randbytes(24 * 16 * 3))
    noise = Image.frombytes("RGB", (width // 2, height // 2), rng.randbytes(width // 2 * (height // 2) * 3))
    base = small.resize((width, height), Image.BICUBIC)
    image = Image.blend(base, noise.resize((width, height), Image.BILINEAR), 0.12)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return width, height, buffer.getvalue()


def _text(rng, x, top, bottom, size=9.5, leading=11.5, columns=52):
    """一栏正文，从 ``top`` 排到 ``bottom``。"""
    lines = [f"BT /F1 {size} Tf {leading} TL {x:.1f} {top:.1f} Td"]
    y = top
    while y > bottom:
        line = ""
        while len(line) < columns:
            line += rng.choice(WORDS) + " "
        lines.append(f"({line.strip()[:columns]}) Tj T*")
        y -= leading
    lines.append("ET")
    return lines


def _plot(rng, x, y, width, height, curves=6, points=400):
    """矢量曲线图：坐标轴加几条折线，每条几百个点。"""
    out = ["0.6 w 0 0 0 RG", f"{x} {y} m {x} {y + height} l S {x} {y} m {x + width} {y} l S"]
    for curve in range(curves):
        out.append(f"{rng.random():.2f} {rng.random():.2f} {rng.random():.2f} RG 0.8 w")
        level = height * (curve + 1) / (curves + 1)
        for i in range(points):
            level = min(height, max(0, level + rng.uniform(-3, 3)))
            out.append(f"{x + width * i / points:.2f} {y + level:.2f} {'l' if i else 'm'}")
        out.append("S")
    return out


def paper_pdf(pages=15, seed=31, size=A4):
    """``pages`` 页的 PDF，返回字节。每页顶上有大号页码，页和页都不一样。"""
    rng = random.Random(seed)
    width, height = size
    objects = [b"", b""]  # 1：目录，2：页面树，最后再填

    def add(body):
        objects.append(body if isinstance(body, bytes) else body.encode("latin-1"))
        return len(objects)

    def stream(head, data):
        return add(f"<< {head} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream")

    font = add("<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>")
    bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    kids = []
    for number in range(1, pages + 1):
        ops = [f"BT /F2 40 Tf 48 {height - 70:.1f} Td (Page {number}) Tj ET"]
        ops += _text(rng, 48, height - 100, 60)
        column = 310
        xobject = ""
        if number % 2:
            w, h, data = _photo(rng)
            photo = stream(
                f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB"
                " /BitsPerComponent 8 /Filter /DCTDecode",
                data,
            )
            xobject = f" /XObject << /Im0 {photo} 0 R >>"
            ops.append(f"q 240 0 0 160 {column} {height - 270:.1f} cm /Im0 Do Q")
        else:
            ops += _plot(rng, column, height - 270, 240, 160)
        ops += _text(rng, column, height - 300, 60)
        content = stream("", "\n".join(ops).encode("latin-1"))
        kids.append(
            add(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Contents {content} 0 R"
                f" /Resources << /Font << /F1 {font} 0 R /F2 {bold} 0 R >>{xobject} >> >>"
            )
        )
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>".encode("latin-1")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{index} 0 obj\n".encode("latin-1") + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode("latin-1"))
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1"))
    return out.getvalue()


def paper_base64(pages=15, **options):
    return base64.b64encode(paper_pdf(pages, **options)).decode()
