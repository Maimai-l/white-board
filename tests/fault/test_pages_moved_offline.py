"""文档板：一台设备断线时照旧的页面写、挪、擦、打字，别的设备这时插入、删掉了页，连上以后都该在原来那一页上。

服务端和页面各算一遍：页面算了马上显示在对的地方，已经发出去的由服务端算（inksync/moves.py、web/moves.js）。
"""

from __future__ import annotations

import asyncio
import random

import ink
import pytest

from inksync import moves
from inksync.hub import Conn
from inksync.policy import Principal
from whiteboard import doc_pages, docs, models
from whiteboard.hub import Hub
from whiteboard.store import BoardStore

PAGE = [600.0, 800.0]


class _Ear:
    def __init__(self):
        self.heard = []

    async def send_json(self, message):
        self.heard.append(message)


def on_page(stroke_id, page, pages=2, at=400.0, x=100):
    """写在第 ``page`` 页（从 0 起）中间的一笔。"""
    one = ink.stroke(stroke_id, x)
    top = docs.layout([PAGE] * pages)[page]["y"]
    one["p"] = [float(x), top + at, 0.5, x + 60.0, top + at + 20, 0.5]
    return one


class Desk:
    """一块两页的文档板，和一台先打开过它、后来断线的设备。"""

    def __init__(self, root):
        self.root = root
        self.hub = Hub(BoardStore(root))

    async def start(self, *strokes):
        doc = models.sanitize_doc({"type": "pdf", "name": "讲义.pdf", "ext": ".pdf", "pages": [PAGE, PAGE]})
        spec = {"canvas": models.doc_canvas(doc), "data": {"doc": doc}}
        self.board = (await self.hub.core.create_board(None, spec))["id"]
        self.epoch = (await self.open()).ws.heard[-1]["epoch"]
        if strokes:
            await self.send(ink.add(*strokes), cid="setup")
        return self

    async def open(self):
        conn = Conn(self.hub.core, "ipad", _Ear(), Principal(id=None, local=True))
        assert await self.hub.core.open(conn, self.board)
        return conn

    async def send(self, op, cid="c1", base=None):
        """断线时写的，连上以后才送到：带着那时的 epoch。"""
        conn = await self.open()
        await self.hub.core.handle_op(conn, self.board, op, cid, epoch=self.epoch, base=base)
        assert "rejected" not in conn.ws.heard[-1], conn.ws.heard[-1]

    async def reopen(self):
        await self.hub.core.stop()
        self.hub = Hub(BoardStore(self.root))

    def pages(self):
        """每一页上有哪些笔画。"""
        runtime = self.hub.core.board(self.board)
        boxes = docs.layout(models.doc_of(runtime.meta)["pages"])
        return [[one["id"] for one in group] for group in docs.group_by_page(runtime.stroke_list(), boxes)]

    def stroke(self, stroke_id):
        return self.hub.core.board(self.board).strokes[stroke_id]

    async def change(self, action, page):
        await self.hub.change_doc_pages(self.board, action, page)


def run(scenario):
    asyncio.run(asyncio.wait_for(scenario, 30))


@pytest.mark.parametrize("restarted", [False, True], ids=["running", "restarted"])
def test_ink_written_offline_stays_on_its_page_when_a_page_is_inserted(tmp_path, restarted):
    async def scenario():
        desk = await Desk(tmp_path).start()
        await desk.change("insert-before", 0)
        if restarted:
            await desk.reopen()
        await desk.send(ink.add(on_page("offline", 1)))
        pages = desk.pages()
        await desk.hub.core.stop()
        # 原来的第 2 页现在是第 3 页
        assert pages == [[], [], ["offline"]]

    run(scenario())


def test_every_way_of_writing_follows_the_page(tmp_path):
    async def scenario():
        box = {**ink.text("box", "第二页的字"), "p": [100.0, 1000.0, 0.0, 300.0, 1040.0, 0.0]}
        desk = await Desk(tmp_path).start(on_page("moved", 0), on_page("rubbed", 1), box)
        await desk.change("insert-before", 0)
        await desk.send(ink.update(on_page("moved", 1)), "c1")  # 从第 1 页挪到第 2 页
        rubbed = on_page("rubbed", 1)["p"]
        await desk.send(ink.mask("rubbed", [5, rubbed[0], rubbed[1], rubbed[3], rubbed[4]]), "c2")
        await desk.send(ink.update({**box, "x": "第二页的字改了"}), "c3", base={"box": box})
        assert desk.pages() == [[], [], ["moved", "rubbed", "box"]]
        now = desk.stroke("rubbed")
        assert now["m"] == [[5, now["p"][0], now["p"][1], now["p"][3], now["p"][4]]]
        assert desk.stroke("box")["x"] == "第二页的字改了" and desk.stroke("box")["p"][1] == 1000 + 824
        await desk.hub.core.stop()

    run(scenario())


def test_ink_on_a_page_that_was_deleted_is_kept(tmp_path):
    async def scenario():
        desk = await Desk(tmp_path).start()
        await desk.change("insert-after", 0)
        desk.epoch = (await desk.open()).ws.heard[-1]["epoch"]  # 看到了三页之后才断线
        await desk.change("delete", 1)
        await desk.send(ink.add(on_page("first", 0, 3), on_page("gone", 1, 3), on_page("last", 2, 3)))
        assert desk.pages() == [["first"], ["gone", "last"]]
        await desk.hub.core.stop()

    run(scenario())


def test_ink_on_a_last_page_that_was_deleted_goes_to_the_page_before(tmp_path):
    """删掉的是最后一页，后面没有页来接替：写在上面的挪到前一页的同一个位置，不能落到画布外面，谁也看不到。"""

    async def scenario():
        desk = await Desk(tmp_path).start()
        await desk.change("insert-after", 1)
        desk.epoch = (await desk.open()).ws.heard[-1]["epoch"]  # 看到了三页之后才断线
        await desk.change("delete", 2)
        await desk.send(ink.add(on_page("gone", 2, 3)))
        assert desk.pages() == [[], ["gone"]]
        assert desk.stroke("gone")["p"] == on_page("gone", 1)["p"]
        await desk.hub.core.stop()

    run(scenario())


def test_ink_written_after_seeing_the_new_pages_is_left_alone(tmp_path):
    async def scenario():
        desk = await Desk(tmp_path).start()
        await desk.change("insert-before", 0)
        desk.epoch = (await desk.open()).ws.heard[-1]["epoch"]
        await desk.send(ink.add(on_page("new", 1, 3)))
        assert desk.pages() == [[], ["new"], []]
        await desk.hub.core.stop()

    run(scenario())


def test_the_rule_matches_what_happens_to_ink_already_there():
    """随便插几次、删几次：已经在板上的一笔怎么挪，断线时写在同一个地方的一笔就怎么挪；从现在的位置也倒推得回去。"""
    dice = random.Random(33)
    for _ in range(100):
        sizes = [[600.0, dice.choice([500.0, 800.0, 841.89])] for _ in range(dice.randint(1, 4))]
        doc = models.sanitize_doc({"type": "pdf", "name": "a.pdf", "ext": ".pdf", "pages": sizes})
        meta = {"id": "b", "data": {"doc": doc}, "canvas": models.doc_canvas(doc), "layers": []}
        height = meta["canvas"]["height"]
        strokes = [ink.stroke(f"s{i}", 0) for i in range(12)]
        for one in strokes:
            top = dice.uniform(-50, height + 50)
            one["p"] = [0.0, top, 0.5, 60.0, top + dice.uniform(0, 80), 0.5]
        written, now = strokes, strokes
        for _ in range(dice.randint(1, 4)):
            sources = models.doc_sources(models.doc_of(meta))
            blanks = [i for i, source in enumerate(sources) if source is None]
            if blanks and dice.random() < 0.5:
                action, page = "delete", dice.choice(blanks)
                new, now = doc_pages.delete_blank(meta, now, page)
            else:
                action, page = dice.choice(["insert-before", "insert-after"]), dice.randrange(len(sources))
                new, now = doc_pages.insert_blank(meta, now, page, after=action == "insert-after")
            meta = {**new, "moves": moves.record(meta, *doc_pages.moved_by(meta, action, page))}
        there = {one["id"]: one for one in now}
        op, _ = moves.carry(ink.add(*written), None, moves.since(meta, moves.START), {})
        for one in op["strokes"]:
            if one["id"] in there:  # 所在那一页被删掉的，板上的跟着删了
                assert one["p"] == pytest.approx(there[one["id"]]["p"], abs=0.01)
