"""文字框：校验、存盘（有字才写成版本 3）、经过服务端同步。"""

from __future__ import annotations

import asyncio
import json
import zlib

import pytest
from helpers import hello, receive, send_op, serve

from inksync import models
from inksync.storage import BASE_FILE_VERSION, FILE_VERSION, FileStorage


def text(text_id="t1", **extra):
    return {
        "id": text_id,
        "tool": "text",
        "color": "#1b1b1f",
        "p": [10, 20, 0, 210, 80, 0],
        "x": "牛顿第二定律\nF = ma",
        "fs": 18,
        **extra,
    }


def test_a_text_box_keeps_its_text_size_and_box():
    clean = models.sanitize_stroke(text(b=[0, 6], br=[3]))
    assert clean["tool"] == "text" and clean["x"] == "牛顿第二定律\nF = ma"
    assert clean["p"] == [10.0, 20.0, 0.0, 210.0, 80.0, 0.0]
    assert clean["fs"] == 18.0 and clean["b"] == [0, 6] and clean["br"] == [3]


def test_box_corners_are_put_in_order_and_never_collapse():
    clean = models.sanitize_stroke(text(p=[210, 80, 0, 10, 20, 0]))
    assert clean["p"] == [10.0, 20.0, 0.0, 210.0, 80.0, 0.0]
    flat = models.sanitize_stroke(text(p=[5, 5, 0, 5, 5, 0]))
    assert flat["p"][3] > flat["p"][0] and flat["p"][4] > flat["p"][1]


def test_bad_text_fields_are_dropped_not_guessed():
    assert models.sanitize_stroke(text(p=[0, 0, 0])) is None
    assert models.sanitize_stroke(text(x=12)) is None
    assert models.sanitize_stroke(text(x="字" * (models.MAX_TEXT_CHARS + 1))) is None
    clean = models.sanitize_stroke(text(b=[4, 2], br=[0, 99], fs="big", color="red"))
    assert "b" not in clean and "br" not in clean
    assert clean["fs"] == 18.0 and clean["color"] == "#1b1b1f"
    assert models.sanitize_stroke(text(fs=10**9))["fs"] == models.MAX_FONT_SIZE
    assert "b" not in models.sanitize_stroke(text(b=[0, 3, 2, 5]))  # 区间重叠


def test_positions_count_an_emoji_as_two():
    """位置按 UTF-16 数，和页面里的一样：粗体到末尾的表情为止时不能当成超出了字的长度。"""
    assert models.sanitize_stroke(text(x="好的😀", b=[2, 4]))["b"] == [2, 4]
    assert models.sanitize_stroke(text(x="😀好的", b=[2, 4], br=[3]))["br"] == [3]
    assert "b" not in models.sanitize_stroke(text(x="好的😀", b=[2, 5]))
    assert "br" not in models.sanitize_stroke(text(x="好的😀", br=[4]))


def test_half_an_emoji_does_not_stop_the_board_from_saving(tmp_path):
    """半个表情写不成 UTF-8：换成占同样长度的「�」，后面的粗体不错位，整块白板照样存得下来。"""
    store = FileStorage(tmp_path)
    clean = models.sanitize_stroke(text(x="好\ud83d的字", b=[2, 3]))
    assert clean["x"] == "好\ufffd的字" and clean["b"] == [2, 3]
    store.write_file(models.new_board_meta("half", {}), [{**clean, "n": 0}])
    _, strokes, problem = store.read_file("half")
    assert problem is None and strokes[0]["x"] == "好\ufffd的字"


def test_line_endings_become_newlines():
    assert models.sanitize_stroke(text(x="a\r\nb\rc"))["x"] == "a\nb\nc"


def _payload(store, board_id):
    return json.loads(zlib.decompress(store.board_path(board_id).read_bytes()))


def test_only_boards_with_text_are_written_as_version_3(tmp_path):
    store = FileStorage(tmp_path)
    ink = {"id": "s1", "tool": "pen", "color": "#000000", "w": 3.0, "p": [0.0, 0.0, 0.5, 1.0, 1.0, 0.5], "n": 0}
    store.write_file(models.new_board_meta("ink", {}), [ink])
    assert _payload(store, "ink")["v"] == BASE_FILE_VERSION == 2
    store.write_file(models.new_board_meta("mixed", {}), [ink, {**models.sanitize_stroke(text(b=[0, 2])), "n": 1}])
    assert _payload(store, "mixed")["v"] == FILE_VERSION == 3
    _, strokes, problem = store.read_file("mixed")
    assert problem is None
    assert strokes[1]["x"] == "牛顿第二定律\nF = ma" and strokes[1]["b"] == [0, 2] and strokes[1]["fs"] == 18.0
    assert strokes[1]["p"] == [10.0, 20.0, 0.0, 210.0, 80.0, 0.0]


def test_text_is_added_updated_and_removed_like_ink(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [text()]})
            added = await receive(ipad, "op")
            assert added["op"]["strokes"][0]["x"] == "牛顿第二定律\nF = ma"
            await send_op(mac, "c2", {"op": "update", "strokes": [text(x="改过的字", fs=27, b=[0, 2])]})
            updated = await receive(ipad, "op")
            assert updated["op"]["op"] == "update"
            assert updated["op"]["strokes"][0]["x"] == "改过的字" and updated["op"]["strokes"][0]["fs"] == 27.0
            await send_op(mac, "c3", {"op": "remove", "ids": ["t1"]})
            assert (await receive(ipad, "op"))["op"]["ids"] == ["t1"]
            await mac.close()
            await ipad.close()

    asyncio.run(main())


def test_auto_width_text_keeps_its_flag_and_never_has_wrap_positions():
    clean = models.sanitize_stroke(text(aw=True, br=[3]))
    assert clean["aw"] == 1 and "br" not in clean
    assert "aw" not in models.sanitize_stroke(text(aw="yes"))


def test_line_spacing_is_kept_in_the_file_or_dropped(tmp_path):
    """行距：合格的存进文件、读回来一样；不合格的整个丢掉，照字号来，字和框不受影响。"""
    store = FileStorage(tmp_path)
    store.write_file(models.new_board_meta("ruled", {}), [{**models.sanitize_stroke(text(lh=25.5)), "n": 0}])
    _, [stroke], problem = store.read_file("ruled")
    assert problem is None and stroke["lh"] == 25.5 and stroke["fs"] == 18.0
    for bad in (0, -3, 0.5, 10**6, "25", True, None, float("nan"), float("inf"), [25]):
        clean = models.sanitize_stroke(text(lh=bad))
        assert "lh" not in clean and clean["x"] == "牛顿第二定律\nF = ma", bad
    assert "lh" not in models.sanitize_stroke(text())


@pytest.mark.parametrize("key", ["fs", "lh"])
def test_a_number_too_big_for_a_float_is_not_a_number(key):
    """JSON 里能写几百位的整数：和 NaN 一样当成不合格，不抛错。"""
    assert not models.is_number(10**400)
    clean = models.sanitize_stroke(text(**{key: 10**400}))
    assert clean["x"] == "牛顿第二定律\nF = ma" and clean["fs"] == 18.0 and "lh" not in clean
    assert models.sanitize_stroke(text(p=[0, 0, 0, 10**400, 10, 0])) is None


def test_opening_a_board_logs_how_many_strokes_and_text_boxes_were_sent(tmp_path, caplog):
    """真机上排查「打开以后字不见了」：日志要能看出那台设备收到了几笔、几个文字框（2026-12-13）。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [text()]})
            await receive(mac, "ack")
            ipad, _ = await hello(client, "b1", client_id="ipad-one", create=None)
            await mac.close()
            await ipad.close()

    with caplog.at_level("INFO", logger="inksync.hub"):
        asyncio.run(main())
    lines = [r.getMessage() for r in caplog.records if "hub.open" in r.getMessage()]
    assert any("整块 1 笔，其中文字框 1 个" in line for line in lines), lines
