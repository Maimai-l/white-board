"""iPad 和 Mac 同步，中间出了事：回答丢了、记录没了、文件换成旧的、断电，内容不能少，也不能多出一份。

随机的那条另外查「没有写重」：每次打的字、插的页都数得出来。"""

import asyncio
import json
import random
import zlib

import pytest
from test_peer import ROUNDS, SEED, Link, Mac, Pad, pdf, pen, picture, play, png, same, text
from whiteboard_kernel import Peer

from whiteboard import models, peersync


def words(shown, board, name="t"):
    return next(one["x"] for one, _ in shown[board][1] if one["id"] == name)


def ids(shown, board):
    return {one["id"] for one, _ in shown[board][1]}


def insert_page(pad, board, after=0):
    body = json.dumps({"action": "insert-after", "page": after}).encode()
    assert pad.host.request("POST", f"/api/board/{board}/pages", body)[0] == 200


async def cut_off(link, method, how, once=""):
    """这一轮的 ``method`` 请求断开：``ask`` 没送到，``answer`` 送到了没有回答。"""
    link.trouble = lambda m, p: how if m == method and once in p else None
    with pytest.raises(Exception, match="连不上"):
        await link.sync()


def notes(pad):
    return list(pad.notes.glob("*/*"))


def test_a_whole_board_sent_without_an_answer_is_not_doubled(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        await mac.do(board, {"op": "add", "strokes": [text("t", "买牛奶")]})
        await link.settle()
        for one in (board, doc):  # iPad 上改过，Mac 上彻底删除了：整块再发过去
            if one == board:
                pad.do(board, {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "鸡蛋"})
            else:
                insert_page(pad, doc)
            await mac.hub.delete_board(one)
            await cut_off(link, "PUT", "answer", f"/api/sync/{one}")
            await link.settle()
            same(await mac.shown(), pad.shown())
        assert words(pad.shown(), board) == "买牛奶鸡蛋"
        assert len(pad.shown()[doc][0]["pages"]) == 3

    play(tmp_path, scenario)


def test_two_ipads_bring_the_same_board_to_another_mac(tmp_path):
    """第一台没有送到，第二台送到了：第一台不能以为那是自己送的，把 Mac 上没有的当成删掉。"""

    async def scenario(mac, pad, link):
        for name in ("mac", "pad"):
            (tmp_path / f"other-{name}").mkdir()
        other_mac, other_pad = Mac(tmp_path / "other-mac"), Pad(tmp_path / "other-pad")
        await other_mac.start()
        other_pad.start()
        try:
            board = (await mac.hub.create_board())["id"]
            await mac.do(board, {"op": "add", "strokes": [pen("a")]})
            await link.settle()
            await Link(mac, other_pad).settle()
            pad.do(board, {"op": "add", "strokes": [pen("only-here")]})
            link = Link(other_mac, pad)
            await cut_off(link, "PUT", "ask", board)
            await Link(other_mac, other_pad).settle()
            await link.settle()
            assert ids(pad.shown(), board) == {"a", "only-here"}
            same(await other_mac.shown(), pad.shown())
        finally:
            other_pad.close()
            await other_mac.client.close()

    play(tmp_path, scenario)


def test_an_old_backup_put_back_before_the_board_was_sent_again(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        old = mac.hub.store.core.board_path(board).read_bytes()
        pad.do(board, {"op": "add", "strokes": [pen("b")]})
        await link.settle()
        mac.hub.store.core.board_path(board).unlink()
        await mac.cut()
        await cut_off(link, "PUT", "ask")
        await mac.client.close()
        (mac.data / "boards" / f"{board}.wbz").write_bytes(old)
        await mac.start()
        await link.settle()
        assert ids(pad.shown(), board) == {"a", "b"}

    play(tmp_path, scenario)


def test_a_purged_board_put_back_counts_as_there_again(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        old = mac.hub.store.core.board_path(board).read_bytes()
        await mac.hub.delete_board(board)
        await link.settle()
        assert board not in pad.shown()
        await mac.client.close()
        (mac.data / "boards" / f"{board}.wbz").write_bytes(old)
        await mac.start()
        await link.settle()
        mac.hub.store.core.board_path(board).unlink()  # 文件不见了，不是删的
        await mac.cut()
        await link.settle()
        assert ids(pad.shown(), board) == {"a"}

    play(tmp_path, scenario)


@pytest.mark.parametrize("which", ["all", "wbk", "json", "bad wbk", "bad json"])
def test_sync_records_lost_or_broken(tmp_path, which):
    """记录没了、坏了，拿自己的和 Mac 上的重新比：不写重，两边写的都在，别的白板照常。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        await mac.do(board, {"op": "add", "strokes": [text("t", "买牛奶"), pen("a")]})
        await link.settle()
        pad.do(board, {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "鸡蛋"})
        insert_page(pad, doc)
        await link.settle()
        pad.do(board, {"op": "remove", "ids": ["a"]}, {"op": "splice", "id": "t", "at": 0, "del": 0, "ins": "早上"})
        await mac.do(board, {"op": "add", "strokes": [pen("m")]})
        for one in notes(pad):
            if which.startswith("bad ") and one.suffix == "." + which[4:]:
                one.write_bytes(b"\0" * 20)
            elif which in ("all", one.suffix[1:]):
                one.unlink()
        other = (await mac.hub.create_board())["id"]
        await mac.do(other, {"op": "add", "strokes": [pen("other")]})
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert words(pad.shown(), board) == "早上买牛奶鸡蛋"
        assert "m" in ids(pad.shown(), board)
        assert len(pad.shown()[doc][0]["pages"]) == 3
        assert ids(pad.shown(), other) == {"other"}

    play(tmp_path, scenario)


def test_the_macs_library_number_is_lost(tmp_path):
    """Mac 的 sync.json 坏了，就是一个新的白板库：从头再比一遍，不会多出一份。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [text("t", "买牛奶")]})
        await link.settle()
        await mac.do(board, {"op": "update", "strokes": [text("t", "买牛奶鸡蛋")]})
        await link.settle()
        await mac.client.close()
        (mac.data / "sync.json").write_bytes(b"")
        await mac.start()
        await link.settle()
        assert len(list(pad.notes.iterdir())) == 2
        same(await mac.shown(), pad.shown())
        assert words(await mac.shown(), board) == "买牛奶鸡蛋"

    play(tmp_path, scenario)


def test_a_batch_is_recognized_after_thousands_of_steps(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [text("t", "买牛奶")]})
        await link.settle()
        pad.do(board, {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "鸡蛋"})
        await cut_off(link, "POST", "answer")
        await mac.hub.core.flush()
        runtime = await mac.hub.core.load(board)
        for index in range(30000):  # Mac 上又写了很久
            mac.hub.core._note(runtime.cids, f"page0000-{index}")
        await mac.do(board, {"op": "add", "strokes": [pen("m")]})
        await mac.hub.core.flush()
        await mac.cut()
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert words(pad.shown(), board) == "买牛奶鸡蛋"

    play(tmp_path, scenario)


def test_writing_while_the_mac_tells_its_pages(tmp_path):
    """iPad 插了一页，Mac 正把整块发给看着的设备，又有人写了一笔：下一轮要拿得到。"""

    async def scenario(mac, pad, link):
        doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        await link.settle()
        insert_page(pad, doc)
        real, left = mac.hub.core.open, ["c"]
        async with mac.client.ws_connect("/ws") as page:
            await page.send_json({"t": "hello", "v": 2, "board": doc, "client": "macpage0"})
            await page.receive_json()

            async def slow(conn, board, **options):
                out = await real(conn, board, **options)
                if left:
                    await mac.do(doc, {"op": "add", "strokes": [pen(left.pop())]})
                return out

            mac.hub.core.open = slow
            await link.settle()
        assert ids(pad.shown(), doc) == {"c"}
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)


@pytest.mark.parametrize("how", ["corrupt", "partial"])
def test_a_damaged_board_edited_anyway_on_the_mac_deletes_nothing_here(tmp_path, how):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [pen("a"), pen("b")]})
        await link.settle()
        core, path = mac.hub.core, mac.hub.store.core.board_path(board)
        core.forget(board)
        if how == "corrupt":
            path.write_bytes(path.read_bytes()[:-30])
        else:
            path.write_bytes(zlib.compress(zlib.decompress(path.read_bytes()).replace(b'"id": "a"', b'"id": "?"')))
        assert (await core.load(board)).locked
        found = await link.sync()
        assert "读不全" in found["failed"][board] and found["held"] == []
        pad.do(board, {"op": "add", "strokes": [pen("d")]})
        assert (await link.sync())["held"] == [board]  # 这里写的 Mac 还没有：先别让页面换过去
        assert await core.unlock(board)
        await mac.do(board, {"op": "add", "strokes": [pen("c")]})
        await link.settle()
        assert ids(pad.shown(), board) == {"a", "b", "c", "d"}
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)


def test_a_new_board_the_mac_cannot_save_is_held(tmp_path, monkeypatch):
    async def scenario(mac, pad, link):
        await link.settle()
        pad.say({"t": "newboard", "kind": "board"})
        board = next(one["board"]["id"] for one in pad.heard if one["t"] == "switch")
        with monkeypatch.context() as patch:

            async def full(*_a, **_k):
                raise peersync.Refused(507, "存不下")

            patch.setattr(peersync, "create", full)
            found = await link.sync()
            assert found["held"] == [board] and board in found["failed"]
        await link.settle()
        assert board in await mac.shown()

    play(tmp_path, scenario)


def test_a_missing_picture_does_not_stop_the_board(tmp_path):
    """Mac 上暂时没有那张图：别的照样同步，图回来了还收得到。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        src = (await asyncio.to_thread(mac.hub.store.pictures.add, png("red")))["src"]
        await mac.do(board, {"op": "add", "strokes": [picture("p", src)]})
        where = mac.hub.store.pictures.path(src)
        kept = where.read_bytes()
        where.unlink()
        await link.settle(left=1)
        pad.do(board, {"op": "update", "strokes": [picture("p", src, 30)]}, {"op": "add", "strokes": [pen("z")]})
        assert (await link.sync())["failed"] == {}
        same(await mac.shown(), pad.shown())
        where.write_bytes(kept)
        await link.settle()
        assert (pad.home / "docs" / f"picture-{src}.png").read_bytes() == kept

    play(tmp_path, scenario)


def test_the_file_goes_missing_while_the_mac_runs(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        mac.hub.store.core.board_path(board).unlink()
        pad.do(board, {"op": "add", "strokes": [pen("b")]})
        await link.settle()
        assert mac.hub.store.core.board_path(board).is_file()
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)


def test_a_text_box_longer_than_its_page(tmp_path):
    """文字框长过了页的分界。Mac 照位置算它在哪一页，iPad 记的是写在哪一页：插页之后两边还得一样。"""

    def grown(top):
        return {**text("t", "字\n" * 20, top), "p": [0, top, 0, 200, top + 600, 0]}

    async def scenario(mac, pad, link):
        doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        for _ in range(2):
            await mac.hub.change_doc_pages(doc, "insert-after", 0)
        await mac.do(doc, {"op": "add", "strokes": [text("t", "字", 600)]})
        await link.settle()
        pad.do(doc, {"op": "update", "strokes": [grown(600)]})
        await link.settle()
        pad.do(doc, {"op": "add", "strokes": [pen("s", 20, 1100)]})
        await mac.hub.change_doc_pages(doc, "insert-after", 3)
        await link.settle()
        same(await mac.shown(), pad.shown())
        head, items = pad.shown()[doc]
        assert len(head["pages"]) == 5
        assert next(place[1] for one, place in items if one["id"] == "s") == 1100
        insert_page(pad, doc, 1)
        await link.settle()
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)


def test_a_refused_batch_changes_nothing(tmp_path, monkeypatch):
    """一批里有一样 Mac 不收：整批都不做，下一轮再发也不会多出一份。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [text("t", "买牛奶")]})
        await link.settle()
        pad.do(
            board, {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "鸡蛋"}, {"op": "meta", "meta": {"name": "x"}}
        )
        with monkeypatch.context() as patch:
            patch.setattr("inksync.models.apply_meta_patch", lambda *_a, **_k: None)
            for _ in range(3):
                assert board in (await link.sync())["failed"]
                assert words(await mac.shown(), board) == "买牛奶"
        await link.settle()
        assert words(await mac.shown(), board) == words(pad.shown(), board) == "买牛奶鸡蛋"

    play(tmp_path, scenario)


class Twins:
    """两边随便写，数着每次打的字和插的页。"""

    def __init__(self, rng, mac, pad):
        self.rng, self.mac, self.pad = rng, mac, pad
        self.count = self.pages = 0
        self.doc = ""
        self.written, self.deleted, self.typed = {}, set(), set()

    def pick(self, *more):
        return self.rng.choice(
            ["add", "text", "type", "type", "remove", "page", "page", "unpage", "mask", "tag", *more]
        )

    def new(self, kind, name, board):
        if kind == "text":
            self.typed.add(f"<{name}>")
        one = (
            text(name, f"<{name}>", self.rng.randint(0, 2500))
            if kind == "text"
            else pen(name, 1, self.rng.randint(0, 2500))
        )
        self.written[name] = board
        return {"op": "add", "strokes": [one]}

    def marking(self, kind, name, inked, all_ids):
        """擦掉一点、分组。没有可以动的返回 None。"""
        if kind == "mask" and inked:
            chains = self.rng.choice([[], [[2.0, 1, 1, 5, 5 + self.count % 7]]])
            return {"op": "mask", "masks": [{"id": self.rng.choice(inked), "m": chains}]}
        if kind == "tag" and all_ids:
            return {"op": "tag", "tags": [{"id": self.rng.choice(all_ids), "grp": name}]}
        return None

    async def on_mac(self):
        rng, hub = self.rng, self.mac.hub
        self.count += 1
        name = f"m{self.count}"
        board = rng.choice(hub.store.list_metas())["id"]
        runtime = await hub.core.load(board)
        items, doc = runtime.strokes, models.doc_of(runtime.meta)
        boxes = [one for one, item in items.items() if item["tool"] == "text"]
        inked = [one for one, item in items.items() if item["tool"] == "pen"]
        kind = self.pick("move")
        if kind == "page" and doc and len(doc["pages"]) < 9:
            self.pages += 1
            await hub.change_doc_pages(board, "insert-after", rng.randrange(len(doc["pages"])))
        elif kind == "unpage" and doc:
            blank = [index for index, source in enumerate(models.doc_sources(doc)) if source is None]
            if blank:
                await hub.change_doc_pages(board, "delete", rng.choice(blank))
                self.deleted |= set(items) - set(hub.core.runtime(board).strokes)
        elif kind == "remove" and items:
            gone = rng.choice(list(items))
            self.deleted.add(gone)
            await self.mac.do(board, {"op": "remove", "ids": [gone]})
        elif kind == "type" and boxes:
            one = items[rng.choice(boxes)]
            self.typed.add(f"<{name}>")
            whole = rng.choice([f"<{name}>" + one["x"], one["x"] + f"<{name}>"])
            await self.mac.do(board, {"op": "update", "strokes": [{**one, "x": whole}]})
        elif kind == "move" and inked:
            one = items[rng.choice(inked)]
            by = rng.choice([-400, 8, 400])
            moved = [value + by if index % 3 == 1 else value for index, value in enumerate(one["p"])]
            await self.mac.do(board, {"op": "update", "strokes": [{**one, "p": moved}]})
        elif op := self.marking(kind, name, inked, list(items)):
            await self.mac.do(board, op)
        elif kind in ("add", "text"):
            await self.mac.do(board, self.new(kind, name, board))

    def on_pad(self):
        rng, shown = self.rng, self.pad.shown()
        self.count += 1
        name = f"p{self.count}"
        board = rng.choice(sorted(shown))
        items, pages = {one["id"]: one for one, _ in shown[board][1]}, shown[board][0]["pages"]
        boxes = [one for one, item in items.items() if item["tool"] == "text"]
        inked = [one for one, item in items.items() if item["tool"] == "pen"]
        kind = self.pick()
        if kind == "page" and pages and len(pages) < 9:
            self.pages += 1
            insert_page(self.pad, board, rng.randrange(len(pages)))
        elif kind == "unpage" and pages:
            body = json.dumps({"action": "delete", "page": rng.randrange(len(pages))}).encode()
            self.pad.host.request("POST", f"/api/board/{board}/pages", body)  # 原件的页不让删，也行
            self.deleted |= set(items) - ids(self.pad.shown(), board)
        elif kind == "remove" and items:
            gone = rng.choice(list(items))
            self.deleted.add(gone)
            self.pad.do(board, {"op": "remove", "ids": [gone]})
        elif kind == "type" and boxes:
            box = rng.choice(boxes)
            self.typed.add(f"<{name}>")
            at = rng.choice([0, len(items[box]["x"])])
            self.pad.do(board, {"op": "splice", "id": box, "at": at, "del": 0, "ins": f"<{name}>"})
        elif op := self.marking(kind, name, inked, list(items)):
            self.pad.do(board, op)
        elif kind in ("add", "text"):
            self.pad.do(board, self.new(kind, name, board))

    async def check(self):
        for side in (await self.mac.shown(), self.pad.shown()):
            assert self.doc not in side or len(side[self.doc][0]["pages"]) <= 2 + self.pages
            for _, items in side.values():
                for one, _ in items:
                    assert not [typed for typed in self.typed if (one["x"] or "").count(typed) > 1], one["x"]

    async def forget_unsaved(self):
        left = {
            one["id"]
            for side in (await self.mac.shown(), self.pad.shown())
            for _, its in side.values()
            for one, _ in its
        }
        self.written = {name: board for name, board in self.written.items() if name in left}


@pytest.mark.parametrize("seed", range(SEED, SEED + ROUNDS))
def test_whatever_happens_nothing_is_there_twice(tmp_path, seed):
    rng = random.Random(seed)

    async def scenario(mac, pad, link):
        both = Twins(rng, mac, pad)
        both.doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        first = (await mac.hub.create_board())["id"]
        await mac.do(first, {"op": "add", "strokes": [text("t0", "开头")]})
        await link.settle()
        for _ in range(60):
            step = rng.random()
            if step < 0.33:
                await both.on_mac()
            elif step < 0.66:
                both.on_pad()
            elif step < 0.71:
                await mac.hub.core.flush()
                pad.host.flush()
            else:
                hit, how = rng.randint(1, 9), rng.choice(["ask", "answer", None])

                def trouble(_method, _path):
                    nonlocal hit
                    hit -= 1
                    return how if hit == 0 else None  # noqa: B023 - 这一轮里就用完了

                link.trouble = trouble
                try:
                    await link.sync()
                except Exception as exc:  # noqa: BLE001 - 只认断开的那种
                    assert "连不上" in str(exc), exc
                cut = rng.choice(["", "", "pad", "mac", "both"])
                if cut in ("pad", "both"):
                    pad.cut()
                if cut in ("mac", "both"):
                    await mac.cut()
                if cut:
                    await both.forget_unsaved()
                await both.check()
        await link.settle()
        mine = await mac.shown()
        same(mine, pad.shown())
        await both.check()
        left = {one["id"] for _, items in mine.values() for one, _ in items}
        assert {name for name in both.written if name not in both.deleted} <= left

    play(tmp_path, scenario)
