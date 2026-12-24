"""造一页有横线的 PDF（答题纸）。tests/test_pagerules.py 和 tests/e2e/test_text_on_lines.py 用。

线画成浅灰：页的图片压过以后灰度会上下差几格，深一点就被截图上量字的 ``is_letter`` 当成字。"""

from __future__ import annotations

WIDE, HIGH = 595, 842
GAP = 25.5
LEFT, RIGHT = 60.0, 520.0
ROWS = [220 + GAP * i for i in range(8)]  # 一排八条，离纸的上边多远
FS = 11
QUESTION = "1. State what this tells you about the solutions of the system of equations."


def page_pdf(content, rotate=0):
    """一页 PDF，看到的总是 595 × 842，``content`` 的坐标从看到的左下角量。``rotate`` 是 90 时纸横着放，转了 90° 才正。"""
    wide, high = (HIGH, WIDE) if rotate else (WIDE, HIGH)
    if rotate:
        content = f"0 1 -1 0 {wide} 0 cm {content}"
    stream = content.encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {wide} {high}] /Rotate {rotate} /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def words(x, y, text, size=FS, gray=0):
    return f"{gray} g BT /F1 {size} Tf {x} {HIGH - y} Td ({text}) Tj ET"


def solid(ys, left=LEFT, right=RIGHT):
    return " ".join(f"0.8 G 0.6 w {left} {HIGH - y} m {right} {HIGH - y} l S" for y in ys)


def dotted(ys, left=LEFT, right=RIGHT):
    """用户的卷子上那样：整排是一条路径，每个点是很短的一段。"""
    dots = (f"{x} {HIGH - y} m {x + 1} {HIGH - y} l" for y in ys for x in range(int(left), int(right), 3))
    return f"0.8 G 0.6 w {' '.join(dots)} S"


def underscores(ys, left=LEFT, right=RIGHT):
    """一串下划线符号：Helvetica 的「_」宽 0.556 个字，线在基线下面 0.1 个字上下。"""
    count = round((right - left) / (0.556 * FS))
    return " ".join(f"0.8 g BT /F1 {FS} Tf {left} {HIGH - y + 0.1 * FS} Td ({'_' * count}) Tj ET" for y in ys)


def full_stops(ys, left=LEFT, right=RIGHT):
    """一长串句点（剑桥的卷子就是这样）：Helvetica 的「.」宽 0.278 个字。"""
    return " ".join(words(left, y, "." * round((right - left) / (0.278 * FS)), gray=0.8) for y in ys)


ASKED = words(LEFT, 180, QUESTION)
LINED = page_pdf(f"{ASKED} {solid(ROWS)}")
