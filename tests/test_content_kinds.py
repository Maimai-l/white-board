"""内容种类登记表（inksync 的 kinds.py、白板的 contentkinds.py）：登记一种新内容就能校验、存盘、导出，
原有的笔迹和文字不受影响。同步、撤销、套索在 tests/e2e/test_content_kinds.py，用的是同一种「印章」。"""

from __future__ import annotations

import io
import json
import zlib

import pytest
from PIL import Image, ImageChops
from stamp_kind import a_stamp, registered

from inksync import models
from inksync.storage import FileStorage
from whiteboard import export

pdfium = pytest.importorskip("pypdfium2")

INK = {"id": "ink", "tool": "pen", "color": "#000000", "w": 6, "p": [0, 150, 1, 400, 150, 1]}
TEXT = {"id": "text", "tool": "text", "color": "#1b1b1f", "p": [100, 300, 0, 300, 340, 0], "x": "F = ma", "fs": 18}


@pytest.fixture
def stamp_kind():
    with registered():
        yield


def cleaned(*raw):
    return [{**models.sanitize_stroke(stroke), "n": i} for i, stroke in enumerate(raw)]


def file_of(store, board_id):
    return json.loads(zlib.decompress(store.board_path(board_id).read_bytes()))


def exported(strokes, **options):
    options = export.parse_options({"frames": [{"x": 0, "y": 0, "w": 400, "h": 400}], "background": False, **options})
    return export.export(models.new_board_meta("b", {}), strokes, options).body


def test_a_new_kind_is_saved_and_read_back_with_its_own_field(tmp_path, stamp_kind):
    store = FileStorage(tmp_path)
    strokes = cleaned(INK, a_stamp(), TEXT)
    store.write_file(models.new_board_meta("b1", {}), strokes)
    _, back, problem = FileStorage(tmp_path).read_file("b1")
    assert problem is None, "自己登记的种类写的文件，自己当成了更新的版本"
    assert back == strokes and back[1]["src"] == "one"
    assert file_of(store, "b1")["v"] == 4
    assert models.sanitize_stroke(a_stamp(src="")) is None, "校验用的是这一种自己的"


def test_boards_without_the_new_kind_are_written_as_before(tmp_path):
    def written(folder):
        store = FileStorage(tmp_path / folder)
        for name, strokes in (("ink", [INK]), ("text", [INK, TEXT])):
            meta = {**models.new_board_meta(name, {}), "created": 1, "updated": 1}
            store.write_file(meta, cleaned(*strokes))
        return [store.board_path(name).read_bytes() for name in ("ink", "text")]

    before = written("before")
    with registered():
        assert written("after") == before


@pytest.mark.parametrize("fmt", ["png", "pdf"])
def test_a_new_kind_is_exported_in_drawing_order(fmt, stamp_kind):
    """笔迹、印章、笔迹叠着：先写的那一笔被印章盖住，后写的压在印章上面。"""
    later = {**INK, "id": "later", "color": "#0000ff", "p": [0, 180, 0.5, 400, 180, 0.5]}
    body = exported(cleaned(INK, a_stamp(), later), format=fmt, dpi=72)
    if fmt == "png":
        image = Image.open(io.BytesIO(body)).convert("RGB")
    else:
        image = pdfium.PdfDocument(body)[0].render(scale=2).to_pil().convert("RGB")

    def share(match):
        """这种颜色占图章右半边（实心的那半）多少：先量出它在图上哪里，不管页边距和缩放。"""
        return sum(1 for pixel in solid.getdata() if match(*pixel)) / (solid.width * solid.height)

    mask = Image.new("L", image.size)
    mask.putdata([255 if r > 200 and g < 80 and b < 80 else 0 for r, g, b in image.getdata()])
    x0, y0, x1, y1 = mask.getbbox()
    assert abs((x1 - x0) / (y1 - y0) - 2) < 0.1, "图章的宽是高的两倍"
    solid = image.crop(((x0 + x1) // 2 + 2, y0 + 2, x1 - 2, y1 - 2))
    assert share(lambda r, g, b: r > 200 and g < 80 and b < 80) > 0.9
    assert share(lambda r, g, b: r < 80 and g < 80 and b < 80) < 0.01, "先写的那一笔应该被盖住"
    assert share(lambda r, g, b: b > 200 and r < 80) > 0.03, "后写的那一笔应该在上面"


def test_a_field_every_kind_may_carry_is_checked_and_saved_for_all_of_them(tmp_path, stamp_kind, monkeypatch):
    """「属于哪个组」「是否锁定」以后这样加：在 COMMON 里加一项，各种内容都认、都存；不合格的只丢这一项。"""
    monkeypatch.setitem(models.COMMON, "grp", lambda value: value if isinstance(value, str) and value else None)
    store = FileStorage(tmp_path)
    strokes = cleaned(*({**stroke, "grp": "g1"} for stroke in (INK, a_stamp(), TEXT)))
    store.write_file(models.new_board_meta("b1", {}), strokes)
    _, back, _ = store.read_file("b1")
    assert [stroke["grp"] for stroke in back] == ["g1"] * 3
    bad = cleaned(*({**stroke, "grp": 5} for stroke in (INK, a_stamp(), TEXT)))
    assert bad == cleaned(INK, a_stamp(), TEXT)


@pytest.mark.parametrize("fmt", ["png", "pdf"])
def test_a_kind_this_version_does_not_know_is_left_out_of_the_export(fmt, caplog):
    """以后的版本写的内容不知道怎么画：跳过并记日志，别的照样导出，不会画成一条斜线。"""
    photo = {**a_stamp(), "tool": "photo"}
    assert exported(cleaned(INK, photo, TEXT), format=fmt, dpi=72)
    assert "跳过 1 样这一版不认识的内容（photo）" in caplog.text
    if fmt == "png":
        with_photo, without = (exported(cleaned(*strokes), format=fmt) for strokes in ([INK, photo], [INK]))
        images = [Image.open(io.BytesIO(body)).convert("RGBA") for body in (with_photo, without)]
        assert max(high for _, high in ImageChops.difference(*images).getextrema()) <= 16  # 墨迹边缘的取整
