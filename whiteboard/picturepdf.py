"""把图片写进 PDF：每张图片文件在一份 PDF 里只放一次，贴几次就画几次。

画法和屏幕一样：先裁出看得见的那一块（:func:`pictures.bounds`），再把整张原图按 :func:`pictures.matrix` 铺上去。
图片文件由 :func:`attach` 事先挂在每一样上（``_file``）；没有挂的、读不出来的画成同样大小的灰框。
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from weakref import WeakKeyDictionary

from . import docproc, inkpdf, pictures

log = logging.getLogger(__name__)

# 图片还没到、读不出来时画的灰框，和页面 pictures.js 的同名常数一致
MISSING = "#d9d9de"
FILE = "_file"
# JPEG 里记着拍的时候怎么拿的相机（EXIF 的方向 1–8）。单位方块里的图转正：存着的 (x, y) 到转正后的 (x, y)，
# 都从左上角量，y 朝下。写成 (a, b, c, d, e, f)，x' = a·x + c·y + e，y' = b·x + d·y + f
UPRIGHT = {
    1: (1, 0, 0, 1, 0, 0),
    2: (-1, 0, 0, 1, 1, 0),
    3: (-1, 0, 0, -1, 1, 1),
    4: (1, 0, 0, -1, 0, 1),
    5: (0, 1, 1, 0, 0, 0),
    6: (0, 1, -1, 0, 1, 0),
    7: (0, -1, -1, 0, 1, 1),
    8: (0, -1, 1, 0, 0, 1),
}


class File:
    """一次导出里的一张图片文件：用到才读，读一次。"""

    def __init__(self, src: str, path: Path) -> None:
        self.src, self.path = src, path
        self.name = f"/WBp{src[:24]}"
        self._read: Optional[Dict[str, Any]] = None
        self._bad = False
        self._placed: "WeakKeyDictionary[Any, Any]" = WeakKeyDictionary()  # 写到哪份 PDF 里 → 那里的对象

    def read(self) -> Optional[Dict[str, Any]]:
        if self._read is None and not self._bad:
            try:
                with tempfile.TemporaryDirectory(prefix="whiteboard-picture-") as folder:
                    done = docproc.call("picture_embed", self.path, limit=docproc.EXPORT_LIMIT, folder=folder).value
                    for part in ("data", "mask", "icc"):
                        at = Path(folder) / part
                        done[part] = at.read_bytes() if at.exists() else None
                    self._read = done
            except (RuntimeError, OSError) as exc:  # DocError 也是 RuntimeError
                log.warning("picturepdf：图片 %s 读不出来，导出成灰框：%s", self.path.name, exc)
                self._bad = True
        return self._read

    def object(self, writer):
        """这份 PDF 里的图片对象，第一次用到时写进去。"""
        placed = self._placed.get(writer)
        if placed is None:
            placed = self._placed[writer] = self._write(writer)
        return placed

    def _write(self, writer):
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject  # noqa: WPS433

        read = self.read()
        width, height = read["size"]

        def stream(data: bytes, colors: int, **more: Any):
            item = StreamObject()
            item._data = data
            entries = {
                "/Type": NameObject("/XObject"),
                "/Subtype": NameObject("/Image"),
                "/Width": NumberObject(width),
                "/Height": NumberObject(height),
                "/ColorSpace": NameObject("/DeviceRGB" if colors == 3 else "/DeviceGray"),
                "/BitsPerComponent": NumberObject(8),
                **more,
            }
            if "/Filter" not in entries:
                parms = {"/Predictor": 15, "/Colors": colors, "/BitsPerComponent": 8, "/Columns": width}
                entries["/Filter"] = NameObject("/FlateDecode")
                entries["/DecodeParms"] = DictionaryObject(
                    {NameObject(key): NumberObject(value) for key, value in parms.items()}
                )
            for key, value in entries.items():
                item[NameObject(key)] = value
            return item

        more: Dict[str, Any] = {"/Filter": NameObject("/DCTDecode")} if read["filter"] == "DCT" else {}
        if read["icc"] is not None:
            profile = StreamObject()
            profile._data = read["icc"]
            profile[NameObject("/N")] = NumberObject(read["colors"])
            profile[NameObject("/Filter")] = NameObject("/FlateDecode")
            more["/ColorSpace"] = ArrayObject([NameObject("/ICCBased"), writer._add_object(profile)])
        if read["mask"] is not None:
            more["/SMask"] = writer._add_object(stream(read["mask"], 1))
        return writer._add_object(stream(read["data"], read["colors"], **more))


def attach(strokes: Sequence[Dict[str, Any]], files: Any) -> List[Dict[str, Any]]:
    """导出之前给每张图片挂上它的文件（``picturefiles.PictureFiles``）；同一张图片共用一个 :class:`File`。"""
    found: Dict[str, Optional[File]] = {}
    out = []
    for stroke in strokes:
        if stroke.get("tool") != pictures.TOOL:
            out.append(stroke)
            continue
        src = stroke["src"]
        if src not in found:
            path = files.path(src) if files is not None else None
            if path is None:
                log.warning("picturepdf.attach：图片 %s 的文件不在，导出成灰框", src)
            found[src] = File(src, path) if path is not None else None
        out.append({**stroke, FILE: found[src]})
    return out


def objects_of(strokes: Sequence[Dict[str, Any]]) -> List[inkpdf.Resource]:
    """这些笔画里的图片要登记的对象；没有挂上文件、读不出来的没有。"""
    files = {id(file): file for file in (stroke.get(FILE) for stroke in strokes) if file is not None and file.read()}
    return [inkpdf.Resource("/XObject", file.name, file.object) for file in files.values()]


def draw(strokes, origin, matrix, quant, dark) -> inkpdf.Ink:
    """一串图片编成 PDF 内容流，参数见 ``inkpdf.content_stream``。"""
    num = inkpdf._num
    a, b, c, d, e, f = matrix or (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    parts = [b"q\n%s cm\n" % b" ".join(_fine(value) for value in (a, b, c, d, e, f))]
    objects: List[inkpdf.Resource] = []
    for stroke in strokes:
        x0, y0, x1, y1 = pictures.bounds(stroke)
        x0, y0, x1, y1 = x0 - origin[0], y0 - origin[1], x1 - origin[0], y1 - origin[1]
        frame = b"%s %s %s %s re" % (num(x0), num(y0), num(x1 - x0), num(y1 - y0))
        file = stroke.get(FILE)
        read = file.read() if file is not None else None
        if read is None:
            parts.append(b"q %s rg %s f Q\n" % (b" ".join(map(num, inkpdf.rgb(MISSING))), frame))
            continue
        placed = _times(_unit(stroke, origin), UPRIGHT[read["turn"]])
        # PDF 里图片铺满单位方块，第一行在上边（y = 1）：上下翻一下
        placed = _times(placed, (1, 0, 0, -1, 0, 1))
        parts.append(b"q %s W n %s cm %s Do Q\n" % (frame, b" ".join(map(_fine, placed)), file.name.encode()))
        objects.append(inkpdf.Resource("/XObject", file.name, file.object))
    return inkpdf.Ink(b"".join(parts) + b"Q\n", set(), [], objects)


def _unit(stroke, origin):
    """转正的整张原图铺在单位方块里时，到白板坐标的变换。"""
    a, b, c, d, e, f = pictures.matrix(stroke)
    width, height = stroke["size"]
    return a * width, b * width, c * height, d * height, e - origin[0], f - origin[1]


def _times(outer, inner):
    """先做 ``inner`` 再做 ``outer``。"""
    a, b, c, d, e, f = outer
    p, q, r, s, t, u = inner
    return a * p + c * q, b * p + d * q, a * r + c * s, b * r + d * s, a * t + c * u + e, b * t + d * u + f


def _fine(value: float) -> bytes:
    """变换的系数要写细一点：``_num`` 只留两三位小数，几千倍的放大之后就差出去了。"""
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    return (text if text not in ("", "-0") else "0").encode("ascii")
