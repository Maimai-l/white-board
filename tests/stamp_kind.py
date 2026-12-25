"""只在测试里登记的一种内容「印章」：一个色块，左边一半是空心的，比笔迹多一个字段 ``src``。

它证明加一种新内容要动几处：这个文件是它服务端的全部（校验、导出），``stamp_kind.js`` 是它页面上的全部，
另外前后端各一行登记（``register``、``PAGE_LINE``）。035 的图片照着这个样子加。
"""

from __future__ import annotations

import contextlib
import hashlib
from pathlib import Path

from inksync import kinds, models
from whiteboard import contentkinds, inkpdf

PAGE_FILE = Path(__file__).with_suffix(".js")
PAGE_LINE = 'import { stamp } from "./stamp_kind.js"; register(stamp);'


def clean_stamp(raw):
    points = models.clean_points(raw.get("p"))
    src = raw.get("src")
    if points is None or len(points) != 6 or not isinstance(src, str) or not src or len(src) > 64:
        return None
    return {
        "id": raw["id"],
        "tool": "stamp",
        "color": models.clean_color(raw),
        "w": 1.0,
        "p": points,
        "dev": models.clean_device(raw),
        "src": src,
    }


def bounds(stroke):
    x0, y0, _, x1, y1, _ = stroke["p"]
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def draw_stamps(strokes, origin, matrix, quant, dark):
    """右半边是 PDF 里的一张图（一个像素拉大），四周一圈边。"""
    parts, images = [b"q\n%s cm\n" % " ".join(map(str, matrix or (1, 0, 0, 1, 0, 0))).encode()], []
    for stroke in strokes:
        x0, y0, x1, y1 = bounds(stroke)
        x0, y0, w, h = x0 - origin[0], y0 - origin[1], x1 - x0, y1 - y0
        rgb = bytes.fromhex(stroke["color"][1:])
        name = f"/WBs{hashlib.sha1(rgb).hexdigest()[:10]}"
        images.append(inkpdf.Resource("/XObject", name, lambda writer, rgb=rgb: _pixel(writer, rgb)))
        parts.append(f"q {w / 2} 0 0 {h} {x0 + w / 2} {y0} cm {name} Do Q\n".encode())
        stroked = " ".join(str(v / 255) for v in rgb)
        parts.append(f"{stroked} RG 4 w {x0 + 2} {y0 + 2} {w - 4} {h - 4} re S\n".encode())
    return inkpdf.Ink(b"".join(parts) + b"Q\n", set(), [], images)


def _pixel(writer, rgb):
    from pypdf.generic import NameObject, NumberObject, StreamObject

    image = StreamObject()
    image._data = rgb
    for key, value in (("/Type", "/XObject"), ("/Subtype", "/Image"), ("/ColorSpace", "/DeviceRGB")):
        image[NameObject(key)] = NameObject(value)
    for key, value in (("/Width", 1), ("/Height", 1), ("/BitsPerComponent", 8)):
        image[NameObject(key)] = NumberObject(value)
    return writer._add_object(image)


STAMP = kinds.Kind("stamp", ("stamp",), clean_stamp, fields=("src",), file_version=4)


@contextlib.contextmanager
def registered():
    """登记这一种，用完恢复原样，不影响别的测试。"""
    before = dict(kinds._by_tool), dict(contentkinds._exports)
    contentkinds.register(STAMP, contentkinds.Export(draw_stamps, bounds))
    try:
        yield
    finally:
        for table, old in zip((kinds._by_tool, contentkinds._exports), before):
            table.clear()
            table.update(old)


def a_stamp(stamp_id="stamp1", at=(100, 100), size=(200, 100), color="#e03131", **extra):
    (x, y), (w, h) = at, size
    return {"id": stamp_id, "tool": "stamp", "color": color, "p": [x, y, 0, x + w, y + h, 0], "src": "one", **extra}
