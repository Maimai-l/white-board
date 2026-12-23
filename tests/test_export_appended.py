"""追加保存过的 PDF：改过的对象写在文件末尾，旧的还留在前面。导出的要和屏幕一样，用最后那一份（033 的 B15）。

macOS 的「预览」就这样保存填好的表单。都是黑盒：导入、写字、导出，看渲染出来的图。
"""

import io

import pytest

from tests.test_export import pypdf
from tests.test_export_left_out import insides
from tests.test_export_odd_pages import BLUE, MEDIA, RED, area_of, stream
from tests.test_export_over_annotations import MISS, OVER, assert_on_top, both_views, covered, form, roundtrip
from tests.test_export_partial_form import exported

OLD_LOOK = b"1 .8 .8 rg 0 0 200 40 re f"
FIELD = b"<</Type/Annot/Subtype/Widget/Rect[100 400 300 440]/F 4/FT/Tx/T(name)/V(Value)/AP<</N 9 0 R>>>>"
BLOCK = b"0 0 1 rg 300 40 60 40 re f"
OBJECTS = {
    1: b"<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[8 0 R]>>>>",
    2: b"<</Type/Pages/Kids[4 0 R]/Count 1>>",
    3: stream(BLOCK),
    4: b"<</Type/Page/Parent 2 0 R/Resources<<>>/Contents 3 0 R/Annots[8 0 R]" + MEDIA + b">>",
    8: FIELD,
}


def section(data, objects, table, previous=None, freed=(), packed=None, trailer=b"/Root 1 0 R", again=1, second=()):
    """在 ``data`` 后面写一批对象，再写一段交叉引用流（它自己是 ``table`` 号对象）。

    ``packed`` 是 (编号, 里面的对象)：几个对象装在一个对象流里。``freed`` 是删掉的编号，``again`` 是它们再用时的第几代。
    ``second`` 是写成第 1 代的编号。
    """
    entries = {number: (0, 0, again) for number in freed}
    if packed:
        number, inside = packed
        bodies = list(inside.values())
        starts = [sum(len(body) + 1 for body in bodies[:i]) for i in range(len(bodies))]
        head = b" ".join(b"%d %d" % pair for pair in zip(inside, starts)) + b" "
        extra = b"<</Type/ObjStm/N %d/First %d" % (len(inside), len(head))
        objects = {**objects, number: stream(head + b" ".join(bodies)).replace(b"<<", extra, 1)}
        entries.update({inner: (2, number, i) for i, inner in enumerate(inside)})
    for number, body in objects.items():
        entries[number] = (1, len(data), int(number in second))
        data += b"%d %d obj\n%s\nendobj\n" % (number, number in second, body)
    entries[table] = (1, len(data), 0)
    numbers = sorted(entries)
    rows = b"".join(bytes([kind]) + a.to_bytes(4) + b.to_bytes(2) for kind, a, b in (entries[n] for n in numbers))
    extra = b"<</Type/XRef/Size 60/W[1 4 2]%s/Index[%s]" % (trailer, b" ".join(b"%d 1" % n for n in numbers))
    if previous is not None:
        extra += b"/Prev %d" % previous
    start = len(data)
    data += b"%d 0 obj\n%s\nendobj\n" % (table, stream(rows).replace(b"<<", extra, 1))
    return data + b"startxref\n%d\n%%%%EOF\n" % start, start


def appended(*saves):
    """存了几次的文件。每一次是 ``(对象, 交叉引用流的编号)``，后面还可以跟 :func:`section` 的别的参数。"""
    data, start = b"%PDF-1.7\n", None
    for objects, table, *rest in saves:
        data, start = section(data, objects, table, start, **(rest[0] if rest else {}))
    return data


NEW, OLD = form(), form(OLD_LOOK)
CASES = {
    # 第一次保存时 9 号是交叉引用流自己，追加时 9 号给了新画的外观
    "number-of-the-table": appended((OBJECTS, 9), ({9: NEW}, 51)),
    # 占过这个编号的是中间那一次的
    "number-of-a-later-table": appended((OBJECTS, 50), ({8: FIELD}, 9), ({9: NEW}, 51)),
    # 反过来：原来是外观，最后一次给了交叉引用流；外观换了编号
    "number-given-to-a-table": appended(({**OBJECTS, 9: OLD}, 50), ({8: FIELD.replace(b"/N 9", b"/N 10"), 10: NEW}, 9)),
    # 普通对象改写过
    "look-rewritten": appended(({**OBJECTS, 9: OLD}, 50), ({9: NEW}, 51)),
    "field-rewritten": appended(({**OBJECTS, 9: OLD, 10: NEW}, 50), ({8: FIELD.replace(b"/N 9", b"/N 10")}, 51)),
    "page-rewritten": appended(
        ({**OBJECTS, 4: OBJECTS[4].replace(MEDIA, b"/MediaBox[0 0 200 200]/Rotate 90"), 9: NEW}, 50),
        ({4: OBJECTS[4]}, 51),
    ),
    "content-rewritten": appended(
        ({**OBJECTS, 3: stream(b"1 0 0 rg 0 0 400 600 re f"), 9: NEW}, 50), ({3: OBJECTS[3]}, 51)
    ),
    # 新的、旧的那份装在对象流里
    "new-one-packed": appended(
        ({**OBJECTS, 8: FIELD.replace(b"/N 9", b"/N 10"), 9: NEW, 10: OLD}, 50), ({}, 51, {"packed": (20, {8: FIELD})})
    ),
    "old-one-packed": appended(
        ({k: v for k, v in OBJECTS.items() if k != 8}, 50, {"packed": (20, {8: FIELD.replace(b"/N 9", b"/N 10")})}),
        ({8: FIELD, 9: NEW, 10: OLD}, 51),
    ),
    # 装在对象流里的都是第 0 代，引用却写成第 1 代
    "packed-with-a-wrong-generation": appended(
        (
            {**{k: v.replace(b"8 0 R", b"8 1 R") for k, v in OBJECTS.items() if k != 8}, 9: NEW},
            50,
            {"packed": (20, {8: FIELD})},
        ),
    ),
}


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("stroke", [OVER, MISS], ids=["over", "beside"])
def test_the_last_version_of_every_object_is_exported(tmp_path, name, stroke):
    screen, png, pdf = roundtrip(tmp_path, CASES[name], stroke)
    assert screen.size == (400, 600) and covered(screen, 170), "屏幕上应该是新的那份"
    assert png.size == (400, 600)
    for image in (png, both_views(pdf)[1]):  # 没碰到的域只有画表单域的阅读器才画
        assert image.size == (400, 600)
        assert covered(image, 170)
        assert area_of(image, BLUE) == (300, 520, 360, 560)
        if stroke == OVER:
            assert_on_top(image, name)
        else:
            assert area_of(image, RED) is not None
    fields = pypdf.PdfReader(io.BytesIO(pdf)).get_fields()
    assert fields["name"]["/V"] == "Value"


def test_a_protected_file_that_was_saved_again(tmp_path):
    """有权限密码的（打开不用密码），旧的交叉引用流的编号给了加密过的外观。"""
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(appended((OBJECTS, 50))))
    writer.encrypt("", owner_password="owner", algorithm="RC4-128")
    data = io.BytesIO()
    writer.write(data)
    first = data.getvalue()
    reader = pypdf.PdfReader(io.BytesIO(first))
    assert reader.is_encrypted and reader.decrypt("")
    field = next(
        item.indirect_reference.idnum for item in map(reader.get_object, reader.xref[0]) if "/FT" in repr(item)
    )
    look = writer._add_object(pypdf.generic.StreamObject())  # 只要一个没用过的编号

    def encrypted(body, number):
        item = pypdf.generic.read_object(io.BytesIO(body + b"\nendobj"), reader)
        out = io.BytesIO()
        reader._encryption.encrypt_object(item, number, 0).write_to_stream(out)
        return out.getvalue()

    trailer = io.BytesIO()
    for key in ("/Root", "/Encrypt", "/ID"):
        trailer.write(key.encode() + b" ")
        reader.trailer.raw_get(key).write_to_stream(trailer)
    start = int(first.rsplit(b"startxref", 1)[1].split()[0])
    table, kwargs = look.idnum, {"trailer": trailer.getvalue()}
    body = FIELD.replace(b"9 0 R", b"%d 0 R" % table)
    second, start = section(first + b"\n", {field: encrypted(body, field)}, table, start, **kwargs)
    third, _ = section(second, {table: encrypted(NEW, table)}, table + 1, start, **kwargs)
    screen, png, pdf = roundtrip(tmp_path, third, MISS)
    for image in (screen, png, both_views(pdf)[1]):
        assert covered(image, 170)


# 最后一次保存时删掉了、但还有人指着的对象：屏幕上没有它
GONE = b"%SECRET\n"
DELETED = {
    "content": appended(
        ({**OBJECTS, 3: stream(GONE + b"1 0 0 rg 0 0 400 600 re f"), 9: NEW}, 50),
        ({4: OBJECTS[4].replace(b"3 0 R", b"[3 0 R 10 0 R]"), 10: stream(BLOCK)}, 51, {"freed": (3,)}),
    ),
    "look": appended(({**OBJECTS, 9: form(GONE + OLD_LOOK)}, 50), ({}, 51, {"freed": (9,)})),
    "packed-look-of-a-note": appended(
        (
            {**OBJECTS, 4: OBJECTS[4].replace(b"8 0 R", b"8 0 R 10 0 R"), 9: NEW},
            50,
            {"packed": (20, {10: FIELD.replace(b"/Widget", b"/Square/Contents(SECRET)").replace(b"400", b"200")})},
        ),
        ({}, 51, {"freed": (10,)}),
    ),
    # 删掉、又用上（第 1 代）、又删掉
    "look-that-was-used-again": appended(
        ({**OBJECTS, 9: NEW}, 50),
        ({}, 51, {"freed": (9,)}),
        ({8: FIELD.replace(b"9 0 R", b"9 1 R"), 9: form(GONE + OLD_LOOK)}, 52, {"second": (9,)}),
        ({}, 53, {"freed": (9,), "again": 2}),
    ),
    # 装着外观的对象流删掉了，里面的也就没有了
    "stream-with-the-look": appended(
        ({**{k: v for k, v in OBJECTS.items() if k != 8}, 9: form(GONE + OLD_LOOK)}, 50, {"packed": (20, {8: FIELD})}),
        ({}, 51, {"freed": (20,)}),
    ),
    # 后来又用上的不算删掉。再用时是第 0 代：pdfium 不认别的代
    "used-again": appended(
        ({**OBJECTS, 3: stream(GONE + b"1 0 0 rg 0 0 400 600 re f"), 9: NEW}, 50),
        ({}, 51, {"freed": (3,), "again": 0}),
        ({3: OBJECTS[3]}, 52),
    ),
}


@pytest.mark.parametrize("way", ["whole", "one"])
@pytest.mark.parametrize("name", DELETED)
def test_a_deleted_object_does_not_come_back(tmp_path, name, way):
    ways = {"whole": (None, None, [0]), "one": (([0], True), [0], [0])}
    body, screens = exported(tmp_path, DELETED[name], way, [(0, MISS)], ways=ways)
    image = both_views(body)[1]
    assert area_of(screens[0], BLUE) == area_of(image, BLUE) == (300, 520, 360, 560)
    assert (
        covered(image, 170)
        == covered(screens[0], 170)
        == (not name.endswith("look") and name != "look-that-was-used-again")
    )
    assert area_of(image, RED)[3] < 270, "删掉的内容又出现了"
    assert b"SECRET" not in insides(body)


REPAIRED = {
    # 目录标成删掉的
    "root": appended(({**OBJECTS, 9: NEW}, 50), ({}, 51, {"freed": (1, 9)})),
    # 装着目录的对象流标成删掉的
    "stream-with-the-root": appended(
        ({**{k: v for k, v in OBJECTS.items() if k != 1}, 9: NEW}, 50, {"packed": (20, {1: OBJECTS[1]})}),
        ({}, 51, {"freed": (20,)}),
    ),
    # 前一段的位置写错了
    "table": appended(({**OBJECTS, 9: NEW}, 50), ({}, 51, {"freed": (9,)})).replace(b"/Prev ", b"/Prev 9"),
    "table-and-stream": appended(
        ({**{k: v for k, v in OBJECTS.items() if k != 8}, 9: NEW}, 50, {"packed": (20, {8: FIELD})}),
        ({}, 51, {"freed": (20,)}),
    ).replace(b"/Prev ", b"/Prev 9"),
}


@pytest.mark.parametrize("way", ["whole", "one"])
@pytest.mark.parametrize("name", REPAIRED)
def test_marks_do_not_count_when_the_table_cannot_be_trusted(tmp_path, name, way):
    """pdfium 这时不管交叉引用，照文件里有的重新列：标成删掉的又都在屏幕上了。"""
    data = REPAIRED[name]
    ways = {"whole": (None, None, [0]), "one": (([0], True), [0], [0])}
    body, screens = exported(tmp_path, data, way, [(0, MISS)], ways=ways)
    image = both_views(body)[1]
    assert covered(screens[0], 170) and covered(image, 170)
    assert area_of(image, BLUE) == area_of(screens[0], BLUE)
