"""选中的页完好，文件别处有一个对象写坏了、读不出来：照常导出，不带它，记一行日志（033 的 B31）。

坏的在选中的页上时不在这里：那要报错，不能悄悄少东西（``test_export_odd_pages.py``）。
"""

import logging

import pytest

from tests.test_export_needed import IMAGE
from tests.test_export_odd_pages import stream
from tests.test_export_partial_form import (
    FONT,
    assert_same_picture,
    both_views,
    exported,
    fields_of,
    filled_form,
)
from tests.test_export_references import PLAIN, STAY, saved, two

# 导入时只选第 1 页、再插入一页空白。在整份都导入的白板上只导出一页，先要拷贝整份，别处坏了仍然导不出来
WAYS = {"one": (([0], False), None, [0]), "with-a-blank": (([0], True), None, [0, None])}
BAD = {
    "garbage": b"@@@ garbage",
    "cut-stream": b"<</Length 99999>>stream\nabc",
    "open-string": b"(abc",
}
LINK = b"/Annots[<</Type/Annot/Subtype/Link/Border[0 0 0]/Rect[0 0 9 9]/Dest(here)>>]"
SHARED = b"/Contents 5 0 R/Resources<</XObject<</Spare 12 0 R>>>>"
ROOT = "Outlines Metadata Names Dests PageLabels StructTreeRoot OCProperties AcroForm Threads Collection".split()
# 名字: (第 1 页, 第 2 页, 目录里的)。坏的是 11 号，12 号是一张图
PLACES = {
    **{key: (PLAIN, PLAIN, b"/%s 11 0 R" % key.encode()) for key in ROOT},
    "note-of-another-page": (PLAIN, PLAIN + b"/Annots[11 0 R]", b""),
    "notes-of-another-page": (PLAIN, PLAIN + b"/Annots 11 0 R", b""),
    "look-of-a-note-of-another-page": (
        SHARED,
        PLAIN + b"/Annots[<</Subtype/Square/Rect[0 0 9 9]/AP<</N 11 0 R>>>>]",
        b"",
    ),
    "resources-of-another-page": (SHARED, b"/Contents 5 0 R/Resources 11 0 R", b""),
    "picture-of-another-page": (SHARED, b"/Contents 5 0 R/Resources<</XObject<</X 11 0 R>>>>", b""),
    "names-of-places": (PLAIN + LINK, PLAIN, b"/Names<</Dests<</Kids[11 0 R]>>>>"),
    "named-place": (PLAIN + LINK, PLAIN, b"/Dests<</here 11 0 R>>"),
    "layer": (PLAIN, PLAIN, b"/OCProperties<</OCGs[11 0 R]/D<</OFF[11 0 R]>>>>"),
    "state-of-layers": (
        b"/Contents 5 0 R/Resources<</Properties<</L 13 0 R>>>>",
        PLAIN,
        b"/OCProperties<</OCGs[13 0 R]/D 11 0 R>>",
    ),
}


def assert_logged_once(caplog, number):
    """说了是哪个对象，而且只说一次：文件里几处都指着它时，日志不刷屏。"""
    found = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING and f"{number} 号对象" in record.getMessage()
    ]
    assert len(found) == 1, found


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("place", PLACES)
def test_a_good_page_is_exported_whatever_is_broken_elsewhere(tmp_path, caplog, place, bad, way):
    first, second, root = PLACES[place]
    objects = two(first, second, root)
    objects.update({(12, 0): IMAGE, (13, 0): b"<</Type/OCG/Name(layer)>>"})
    objects[5, 0] = stream(STAY + (b"/OC /L BDC EMC" if b"/L " in first else b""))
    body, screens = exported(tmp_path, saved({**objects, (11, 0): BAD[bad]}), way, ways=WAYS)
    assert_same_picture(both_views(body)[1], screens[0], place)
    if place != "layer":  # 没有用到的图层，不去读
        assert_logged_once(caplog, 11)


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("bad", BAD)
def test_a_broken_part_of_the_page_itself_is_still_an_error(tmp_path, bad, way):
    """页上画着它：少了什么要说出来，不能交出缺一块的文件。"""
    page = b"/Contents 7 0 R/Resources<</XObject<</N 11 0 R/Spare 12 0 R>>>>"
    data = saved({**two(page, SHARED), (12, 0): IMAGE, (11, 0): BAD[bad]})
    with pytest.raises(AssertionError, match="写不回 PDF"):
        exported(tmp_path, data, way, ways=WAYS)


# 名字: (名单里另外的域, 第 1 页另外的批注, 从 140 号起的对象, 表单里另外的)。最后一个对象是坏的
FIELDS = {
    "field": (b" 140 0 R", b"", [], FONT),
    "field-under-a-field": (b" 140 0 R", b"", [b"<</T(q)/Kids[141 0 R]>>"], FONT),
    "field-above": (
        b"",
        b" 140 0 R",
        [b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/FT/Tx/T(x)/Parent 141 0 R>>"],
        FONT,
    ),
    "options-of-the-field-above": (
        b" 141 0 R",
        b" 140 0 R",
        [
            b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/Parent 141 0 R>>",
            b"<</FT/Tx/T(x)/Kids[140 0 R]/Mine 142 0 R>>",
        ],
        FONT,
    ),
    "font-of-the-form": (b"", b"", [], FONT.replace(b"/Helv<<", b"/Bad 140 0 R/Helv<<")),
    "resources-of-the-form": (b"", b"", [], b"/DR 140 0 R/DA(/Helv 12 Tf 0 g)"),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("name", FIELDS)
def test_the_other_fields_survive_a_broken_one(tmp_path, caplog, name, bad, way):
    fields, first, extra, acroform = FIELDS[name]
    data = filled_form(fields=fields, first=first, extra=[*extra, BAD[bad]], acroform=acroform)
    body, screens = exported(tmp_path, data, way, ways=WAYS)
    assert_same_picture(both_views(body)[1], screens[0], name)
    values = fields_of(body)
    assert values["a0"] == "VALUE0" and values["name"] == "SHARED"
    assert_logged_once(caplog, 140 + len(extra))
