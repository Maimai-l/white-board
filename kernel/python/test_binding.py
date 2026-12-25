"""绑定自己的测试：契约（tests/contract）没有覆盖的部分，和现在的应用互相读文件。

PYTHONPATH=kernel/python:packages/inksync python -m pytest kernel/python"""

import asyncio
import json
import random
import zlib
from pathlib import Path

import pytest
from inksync import FileStorage
from whiteboard_kernel import Kernel, KernelError

COMPAT = Path(__file__).resolve().parents[2] / "tests/fixtures/compat"


def text(words):
    return {"id": "t", "tool": "text", "color": "#112233", "w": 1, "fs": 18, "x": words, "p": [0, 0, 0, 200, 40, 0]}


def run(scenario):
    return asyncio.run(asyncio.wait_for(scenario, 60))


def read_with_the_app(root, board, blob):
    store = FileStorage(root)
    try:
        store.board_path(board).write_bytes(blob)
        return store.read_file(board)
    finally:
        store.close()


def test_two_devices_type_offline_and_end_up_the_same(tmp_path):
    async def scenario():
        mac, pad = Kernel(tmp_path / "mac"), Kernel(tmp_path / "pad")
        await mac.open("b", {})
        await mac.apply("b", "1", {"op": "add", "strokes": [text("买牛奶")]})
        assert await pad.merge(await mac.changes(await pad.have())) == []
        heard = []
        mac.on("changed", lambda board, op: heard.append(op["strokes"][0]["x"]))
        await mac.apply("b", "2", {"op": "splice", "id": "t", "at": 1, "del": 0, "ins": "两盒"})
        await pad.apply("b", "3", {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "和鸡蛋"})
        for one, other in ((mac, pad), (pad, mac)):
            await one.merge(await other.changes(await one.have()))
        found = [(await one.snapshot("b"))["strokes"][0]["x"] for one in (mac, pad)]
        assert found == ["买两盒牛奶和鸡蛋"] * 2 and heard == ["买两盒牛奶", "买两盒牛奶和鸡蛋"]
        assert await mac.changes(await pad.have()) == b""
        await mac.close()
        await pad.close()

    run(scenario())


def test_what_is_wrong_is_said(tmp_path):
    async def scenario():
        kernel = Kernel(tmp_path)
        with pytest.raises(KernelError, match="另一个程序"):
            Kernel(tmp_path)
        with pytest.raises(KernelError):
            await kernel.import_wbz("b", b"nothing")
        with pytest.raises(ValueError):
            await kernel.open("b\0c", {})
        await kernel.open("b", {})
        # 一个听的人出错，不影响操作，也不影响别的听的人
        heard = []
        kernel.on("changed", lambda *_args: 1 / 0)
        kernel.on("changed", lambda *args: heard.append(args))
        assert (await kernel.apply("b", "1", {"op": "add", "strokes": [text("字")]}))["status"] == "applied"
        assert len(heard) == 1
        await kernel.close()
        with pytest.raises(KernelError, match="关掉"):
            await kernel.boards()

    run(scenario())


@pytest.mark.parametrize("board", sorted(path.stem for path in (COMPAT / "data/boards").glob("*.wbz")))
def test_the_app_reads_what_comes_out_the_same_as_what_went_in(tmp_path, board):
    before = (COMPAT / f"data/boards/{board}.wbz").read_bytes()

    async def scenario():
        kernel = Kernel(tmp_path / "kernel")
        await kernel.import_wbz(board, before)
        blob = await kernel.export_wbz(board)
        await kernel.close()
        return blob

    after = run(scenario())
    assert read_with_the_app(tmp_path / "1", board, after) == read_with_the_app(tmp_path / "2", board, before)


def test_random_boards_written_by_the_app_survive_the_round_trip(tmp_path):
    """应用自己写的文件：各种笔、遮罩、切口、文字框，导入再导出，应用读到的一样。"""
    rng = random.Random(5)

    def points(count):
        # 压感存成 0 到 255，坐标存到 1/8
        return [
            v
            for _ in range(count)
            for v in (rng.randint(-9999, 9999) / 8, rng.randint(-999, 999) / 8, rng.randint(0, 255) / 255)
        ]

    strokes = []
    for i in range(300):
        one = {"id": f"s{i}", "color": f"#{rng.randrange(1 << 24):06x}", "n": i * 2, "dev": rng.choice(["", "ipad"])}
        if i % 5 == 0:
            words = "".join(rng.choice("买牛奶ab \n😀") for _ in range(rng.randint(1, 30)))
            length = len(words.encode("utf-16-le")) // 2
            one |= {"tool": "text", "w": 1.0, "fs": 18.5, "x": words, "p": [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]}
            if length == len(words) > 3:  # 带表情的粗体现在的应用读不全，见 README
                one["b"] = [1, 3]
        else:
            one |= {
                "tool": rng.choice(["pen", "marker", "highlighter"]),
                "w": rng.randint(1, 90) / 3,
                "p": points(rng.randint(1, 60)),
            }
            if i % 3 == 0:
                one["m"] = [[rng.randint(1, 50) / 7, *(rng.randint(0, 999) / 7 for _ in range(rng.choice([4, 6])))]]
            if i % 7 == 0:
                one["cut"] = rng.randint(1, 3)
            if one["tool"] != "pen" or i % 5:
                one["tip"] = rng.randint(4, 15)
        strokes.append(one)
    meta = {"id": "b", "name": "随机", "created": 1700000000.25, "updated": 1700000100.125, "data": {"folder": "数学"}}
    store = FileStorage(tmp_path / "app")
    store.write_file(meta, strokes)
    before = store.board_path("b").read_bytes()
    store.close()

    async def scenario():
        kernel = Kernel(tmp_path / "kernel")
        await kernel.import_wbz("b", before)
        await kernel.flush()
        await kernel.close(save=False)
        kernel = Kernel(tmp_path / "kernel")
        blob = await kernel.export_wbz("b")
        await kernel.close()
        return blob

    after = run(scenario())
    first, second = (json.loads(zlib.decompress(blob)) for blob in (before, after))
    assert [one["p"] for one in second["strokes"]] == [one["p"] for one in first["strokes"]]
    assert read_with_the_app(tmp_path / "1", "b", after) == read_with_the_app(tmp_path / "2", "b", before)
