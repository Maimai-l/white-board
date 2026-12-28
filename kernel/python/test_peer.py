"""iPad 的白板库和一台真的 Mac 服务端同步（kernel/src/peer.rs、whiteboard/peersync.py）。

Mac 这一边就是应用现在的 Hub 和路由，走真的 HTTP；iPad 这一边是编译好的内核。随机的那条在两边随便写、改、删、
插页，中间丢请求、丢回答、断电、把 Mac 的文件换回旧的，最后两边要一样，写过的一笔都不能少。

WB_PEER_ROUNDS 是随机的跑几遍，WB_PEER_SEED 是从哪个种子开始。"""

import asyncio
import hashlib
import io
import json
import os
import random
import shutil

import pytest
from aiohttp.test_utils import TestClient, TestServer
from whiteboard_kernel import Host, KernelError, Peer

from whiteboard import models
from whiteboard.config import Config
from whiteboard.pairing import authorization
from whiteboard.routes import access
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore

ROUNDS = int(os.environ.get("WB_PEER_ROUNDS", "12"))
SEED = int(os.environ.get("WB_PEER_SEED", "1"))


def pen(name, x=0.0, y=0.0, color="#112233"):
    return {"id": name, "tool": "pen", "color": color, "w": 2.0, "p": [x, y, 1.0, x + 20, y + 12.25, 1.0]}


def text(name, words, y=0.0):
    p = [0.0, y, 0.0, 200.0, y + 40, 0.0]
    return {"id": name, "tool": "text", "color": "#112233", "w": 1.0, "fs": 18.0, "x": words, "p": p}


def pdf(pages=3):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for index in range(pages):
        writer.add_blank_page(width=300 + 10 * index, height=400)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class Mac:
    def __init__(self, root):
        self.root, self.generation, self.client, self.count = root, 0, None, 0

    @property
    def data(self):
        return self.root / f"mac{self.generation}"

    async def start(self):
        config = Config(path=self.root / f"config{self.generation}.json")
        config.data_dir = self.data
        app = create_app(config, BoardStore(self.data))
        pairing = app[access.PAIRING_KEY]
        _, key = pairing.claim(pairing.open()["code"], "pad", "iPad")
        self.hub = app[HUB_KEY]
        self.hub.core.autosave = 3600  # 什么时候存由测试决定
        self.client = TestClient(TestServer(app), headers={"Authorization": authorization("pad", key)})
        await self.client.start_server()

    async def cut(self):
        """断电：没有存进文件的都没有了。"""
        old, client = self.data, self.client
        self.generation += 1
        shutil.copytree(old, self.data, ignore=shutil.ignore_patterns(".tmp-*"))
        await client.close()
        await self.start()

    async def do(self, board, *ops):
        self.count += 1
        await self.hub.core.apply_batch(board, list(ops), f"mac-{self.generation}-{self.count}")

    async def shown(self):
        out = {}
        for meta in self.hub.store.list_metas():
            runtime = await self.hub.core.load(meta["id"])
            out[meta["id"]] = plain(runtime.meta, runtime.stroke_list())
        return out


class Pad:
    def __init__(self, root):
        self.root, self.generation, self.host, self.count = root, 0, None, 0

    def start(self):
        self.home, self.notes = self.root / f"pad{self.generation}", self.root / f"notes{self.generation}"
        self.host, self.peer = Host(self.home, {"info": {}}), Peer(self.notes)
        self.conn = self.host.connect()
        self.say({"t": "hello", "v": 2, "follow": True, "client": f"padpage{self.generation}"})

    def cut(self):
        old = self.home, self.notes
        self.generation += 1
        for path, name in zip(old, ("pad", "notes")):
            shutil.copytree(path, self.root / f"{name}{self.generation}")
        self.close()
        self.start()

    def close(self):
        self.host.close()
        self.peer.close()

    def say(self, msg):
        self.host.receive(self.conn, json.dumps(msg))
        self.heard = [json.loads(words) for _, words in self.host.outgoing() if words]
        return self.heard

    def do(self, board, *ops):
        for op in ops:
            self.count += 1
            cid = f"padpage{self.generation}-{self.count}"
            ack = [one for one in self.say({"t": "op", "cid": cid, "board": board, "op": op}) if one["t"] == "ack"]
            assert "rejected" not in ack[0], (op, ack)

    def boards(self):
        return {one["id"]: one for one in json.loads(self.host.request("GET", "/api/boards")[2])["boards"]}

    def shown(self):
        out = {}
        conn = self.host.connect()
        hello = {"t": "hello", "v": 2, "readonly": True, "client": "reader00"}
        first = True
        for board in self.boards():
            self.host.receive(conn, json.dumps({**hello, "board": board} if first else {"t": "open", "board": board}))
            first = False
            found = [json.loads(words) for one, words in self.host.outgoing() if one == conn and words]
            whole = next(one for one in found if one["t"] == "init")
            out[board] = plain(whole["board"], whole["strokes"])
        self.host.gone(conn)
        return out


def plain(meta, strokes):
    """两边应该一样的那些，坐标只看到半个单位：每边挪页时各自取整。"""
    keys = ("id", "tool", "color", "x", "grp", "lock", "src")
    items = [({key: one.get(key) for key in keys}, [round(v, 2) for v in one["p"]]) for one in strokes]
    doc = (meta.get("data") or {}).get("doc") or {}
    head = {"name": meta["name"], "background": meta["background"], "folder": models.folder_of(meta) or ""}
    head["trashed"] = models.trashed_at(meta) is not None
    head["pages"] = [[round(side, 2) for side in page] for page in doc.get("pages") or []]
    return head, items


def same(mac, pad):
    assert sorted(mac) == sorted(pad)
    for board, (head, items) in mac.items():
        other, others = pad[board]
        assert head == other, board
        assert [one for one, _ in items] == [one for one, _ in others], board
        for (one, p), (_, q) in zip(items, others):
            assert p == pytest.approx(q, abs=0.7), (board, one)


class Link:
    """两边之间的网。``lose``：下一个这种请求丢掉什么，``"ask"`` 没到，``"answer"`` 做了但回答没到。"""

    def __init__(self, mac, pad):
        self.mac, self.pad, self.log = mac, pad, []
        self.trouble = lambda method, path: None

    async def sync(self, files=0):
        """同步一轮白板；``files``：改要缺的原件和图片，最多这么多个。"""
        loop = asyncio.get_running_loop()

        async def send(method, path, body):
            async with self.mac.client.request(method, path, data=body) as response:
                return response.status, await response.read()

        def ask(method, path, body):
            trouble = self.trouble(method, path)
            if trouble == "ask":
                return 0, b""
            status, content = asyncio.run_coroutine_threadsafe(send(method, path, body), loop).result()
            self.log.append((method, path, status))
            return (0, b"") if trouble == "answer" else (status, content)

        return await loop.run_in_executor(None, self.pad.host.sync, self.pad.peer, ask, files)

    async def settle(self, left=0):
        """一直同步到没有事做。``left``：Mac 上也没有的文件有几个。"""
        self.trouble = lambda method, path: None
        for _ in range(8):
            assert (found := await self.sync())["failed"] == {}, (found, self.log[-8:])
            files = await self.sync(100)
            assert files["left"] == left and files["failed"] == {}, (files, self.log[-8:])
            if found["done"] == files["files"] == 0:
                return
        raise AssertionError(f"一直在同步，停不下来：{self.log[-8:]}")


def play(tmp_path, scenario, seconds=120):
    async def main():
        mac, pad = Mac(tmp_path), Pad(tmp_path)
        await mac.start()
        pad.start()
        try:
            await scenario(mac, pad, Link(mac, pad))
        finally:
            pad.close()
            await mac.client.close()

    asyncio.run(asyncio.wait_for(main(), seconds))


def test_boards_from_both_sides_end_up_on_both(tmp_path):
    async def scenario(mac, pad, link):
        here = (await mac.hub.create_board("board", "", "Mac 上的"))["id"]
        await mac.do(here, {"op": "add", "strokes": [pen("a"), text("t", "买牛奶")]})
        there = next(iter(pad.boards()))
        pad.do(there, {"op": "add", "strokes": [pen("b")]})
        await link.settle()
        assert {here, there} <= set(pad.boards())
        same(await mac.shown(), pad.shown())

        # 都不连着时在同一句话里各写一点
        await mac.do(here, {"op": "update", "strokes": [text("t", "买两盒牛奶")]})
        pad.do(here, {"op": "splice", "id": "t", "at": 3, "del": 0, "ins": "和鸡蛋"}, {"op": "remove", "ids": ["a"]})
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert [one["x"] for one, _ in pad.shown()[here][1]] == ["买两盒牛奶和鸡蛋"]

    play(tmp_path, scenario)


def test_a_page_that_changes_sides_knows_it_is_the_same_board(tmp_path):
    """页面从 Mac 换到 iPad 自己的白板库时，没收到回执的几步要接着发：靠 epoch 里白板的标记认出是同一块（net.js 的
    sameBoard）。标记对不上的话，写的字会当成是另一块已经删掉的白板上的。"""

    def mark(epoch):
        return epoch.split("-")[0].split(".")[2]

    async def scenario(mac, pad, link):
        made = (await mac.hub.create_board("board", "", "Mac 上的"))["id"]
        whole = await mac.hub.core.create_board(None, meta={**models.new_board_meta(None), "created": 1700000000})
        await mac.hub.create_board("note", "", "另一块")
        await link.settle()
        boards = {**pad.boards()}
        assert {made, whole["id"]} <= set(boards) and len(boards) > 3
        marks = set()
        for board in boards:
            pad.say({"t": "sel", "board": board})
            mine = next(one["epoch"] for one in pad.heard if one["t"] == "switch" and one["board"]["id"] == board)
            assert mark(mine) == mark((await mac.hub.core.load(board)).epoch), board
            marks.add(mark(mine))
        assert len(marks) == len(boards)

    play(tmp_path, scenario)


def test_nothing_new_asks_only_for_the_list(tmp_path):
    async def scenario(mac, pad, link):
        await mac.do((await mac.hub.create_board())["id"], {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        link.log.clear()
        assert (await link.sync())["done"] == 0
        assert link.log == [("GET", "/api/sync", 200)]

    play(tmp_path, scenario)


def test_a_lost_answer_does_not_bring_back_what_was_deleted_since(tmp_path):
    """这一批 Mac 做了，回答没到；Mac 上接着把它删掉。下次不能当成没发过，再发一遍。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await link.settle()
        pad.do(board, {"op": "add", "strokes": [pen("a"), pen("b")]})
        link.trouble = lambda method, path: "answer" if method == "POST" else None
        with pytest.raises(Exception, match="连不上"):
            await link.sync()
        await mac.do(board, {"op": "remove", "ids": ["a"]})
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert [one["id"] for one, _ in pad.shown()[board][1]] == ["b"]

    play(tmp_path, scenario)


def test_an_old_file_on_the_mac_does_not_delete_what_came_later(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        old = mac.hub.store.core.board_path(board).read_bytes()
        await mac.do(board, {"op": "add", "strokes": [pen("b")]})
        await link.settle()
        path = mac.hub.store.core.board_path(board)
        await mac.hub.core.flush()
        path.write_bytes(old)
        await mac.cut()
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert [one["id"] for one, _ in pad.shown()[board][1]] == ["a", "b"]

    play(tmp_path, scenario)


def test_purging_goes_across_but_a_lost_file_does_not(tmp_path):
    async def scenario(mac, pad, link):
        boards = [(await mac.hub.create_board())["id"] for _ in range(3)]
        for board in boards:
            await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        await link.settle()
        await mac.hub.trash_board(boards[0])
        await mac.hub.purge_board(boards[0])
        pad.say({"t": "delboard", "board": boards[1]})
        pad.say({"t": "purge", "board": boards[1]})
        await mac.hub.core.flush()
        mac.hub.store.core.board_path(boards[2]).unlink()
        await mac.cut()
        await link.settle()
        found = pad.shown()
        same(await mac.shown(), found)
        assert boards[0] not in found and boards[1] not in found and len(found[boards[2]][1]) == 1

    play(tmp_path, scenario)


def test_documents_come_with_their_files(tmp_path):
    """原件和图片跟着走，插页删页两边都能做。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.import_doc(pdf(), "讲义.pdf"))["id"]
        await link.settle()
        assert (pad.home / "docs" / f"{board}.pdf").read_bytes() == mac.hub.store.doc_path(board).read_bytes()

        # iPad 上导入的一份
        info = {"id": "padimport", "ext": ".pdf", "name": "作业.pdf", "type": "pdf", "pages": [[300, 400]] * 2}
        (pad.home / "incoming" / "padimport.pdf").write_bytes(pdf(2))
        status, _, body = pad.host.request("POST", "own/file", json.dumps({**info, "total": 2, "open": True}).encode())
        assert status == 200, body
        await link.settle()
        same(await mac.shown(), pad.shown())
        taken = json.loads(body)["board"]["id"]
        original = pad.home / "docs" / f"{taken}.pdf"
        assert mac.hub.store.doc_path(taken).read_bytes() == original.read_bytes()

        await mac.hub.change_doc_pages(board, "insert-after", 0)
        body = json.dumps({"action": "insert-after", "page": 1}).encode()
        assert pad.host.request("POST", f"/api/board/{board}/pages", body)[0] == 200
        await mac.do(board, {"op": "add", "strokes": [pen("m", 20, 430)]})
        pad.do(board, {"op": "add", "strokes": [pen("p", 20, 10)]})
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert len(pad.shown()[board][0]["pages"]) == 5

    play(tmp_path, scenario)


def test_a_document_is_marked_until_its_file_is_here(tmp_path):
    """白板先到，原件一个一个地要；没到的在列表里标着。"""

    async def scenario(mac, pad, link):
        boards = [(await mac.hub.import_doc(pdf(), f"{n}.pdf"))["id"] for n in range(3)]
        assert (await link.sync())["left"] == 3, "外壳照这个数去要"
        count = len(mac.hub.store.list_metas())
        assert pad.peer.progress[1] == count and len(pad.boards()) == count

        def absent():
            listed = pad.say({"t": "sel", "board": boards[0]}) or pad.say({"t": "sel", "board": boards[1]})
            found = next(one for one in reversed(listed) if "boards" in one)
            return {one["id"] for one in found["boards"] if one.get("absent")}

        assert absent() == set(boards)
        found = await link.sync(1)
        assert (found["files"], found["left"]) == (1, 2)
        told = [json.loads(words) for _, words in pad.host.outgoing() if words]
        assert sum(bool(one.get("absent")) for one in told[-1]["boards"]) == 2

        link.trouble = lambda method, path: "ask" if "/file/" in path else None
        with pytest.raises(KernelError):
            await link.sync(9)
        await link.settle()
        assert absent() == set()

    play(tmp_path, scenario)


async def both(mac, pad, board, cid, op, before=None):
    """网页发给 Mac、Mac 收下了，换到 iPad 自己的库又发了一遍：同一个编号。"""
    await mac.hub.core.apply_batch(board, [op], cid)
    ask = {"t": "op", "cid": cid, "board": board, "op": op, **({"base": before} if before else {})}
    assert next(one for one in pad.say(ask) if one["t"] == "ack")["cid"] == cid


@pytest.mark.parametrize("later", [False, True])
def test_what_was_sent_to_both_is_there_once(tmp_path, later):
    """走出 Wi-Fi 的那一刻：Mac 收下的最后几步，iPad 又做了一遍，接着往下写。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        old = text("t", "买牛奶")
        await mac.do(board, {"op": "add", "strokes": [old]})
        await link.settle()
        new = text("t", "买牛奶和鸡蛋")
        await both(mac, pad, board, "page-1", {"op": "add", "strokes": [pen("a")]})
        await both(mac, pad, board, "page-2", {"op": "update", "strokes": [new]}, {"t": old})
        await both(mac, pad, board, "page-3", {"op": "add", "strokes": [text("u", "作业", 80)]})
        want = "买牛奶和鸡蛋"
        if later:
            want = "买牛奶和鸡蛋、面包"
            pad.do(board, {"op": "update", "strokes": [text("t", want)]})
        await link.settle()
        same(await mac.shown(), pad.shown())
        strokes = [one for one, _ in pad.shown()[board][1]]
        assert {one["id"]: one.get("x") for one in strokes} == {"a": None, "t": want, "u": "作业"}

    play(tmp_path, scenario)


def test_each_side_knows_what_the_other_was_sent(tmp_path):
    """换一边连，网页把刚发过的再发一遍：已经同步过去的不再做。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        old, new = text("t", "买"), text("t", "买牛奶")
        await mac.do(board, {"op": "add", "strokes": [old]})
        await mac.hub.core.apply_batch(board, [{"op": "update", "strokes": [new]}], "page-1")
        await link.settle()
        pad.say(
            {"t": "op", "cid": "page-1", "board": board, "op": {"op": "update", "strokes": [new]}, "base": {"t": old}}
        )
        newer = text("t", "买牛奶面包")
        pad.say(
            {"t": "op", "cid": "page-2", "board": board, "op": {"op": "update", "strokes": [newer]}, "base": {"t": new}}
        )
        pad.say({"t": "sel", "create": {}})
        fresh = next(iter(set(pad.boards()) - {board}))
        pad.say({"t": "op", "cid": "page-3", "board": fresh, "op": {"op": "add", "strokes": [pen("a")]}})
        await link.settle()
        assert "page-2" in (await mac.hub.core.load(board)).cids
        assert "page-3" in (await mac.hub.core.load(fresh)).cids
        same(await mac.shown(), pad.shown())
        assert [one["x"] for one, _ in pad.shown()[board][1]] == ["买牛奶面包"]
        count = len(link.log)
        await link.sync()
        assert len(link.log) == count + 1  # 只问了有哪些白板

    play(tmp_path, scenario)


def png(color):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 20), color).save(out, "PNG")
    return out.getvalue()


def picture(name, src, y=0.0):
    p = [0.0, y, 0.0, 80.0, y + 40, 0.0]
    return {"id": name, "tool": "image", "color": "#000000", "w": 1.0, "p": p, "src": src, "size": [40, 20]}


def test_pictures_come_with_their_files(tmp_path):
    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        red, blue = png("red"), png("blue")
        src = (await asyncio.to_thread(mac.hub.store.pictures.add, red))["src"]
        await mac.do(board, {"op": "add", "strokes": [picture("a", src)]})
        await link.settle()
        assert (pad.home / "docs" / f"picture-{src}.png").read_bytes() == red

        other = hashlib.sha256(blue).hexdigest()[:40]
        (pad.home / "docs" / f"picture-{other}.png").write_bytes(blue)
        pad.do(board, {"op": "add", "strokes": [picture("b", other, 50)]})
        await link.settle()
        assert mac.hub.store.pictures.path(other).read_bytes() == blue
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)


def test_writing_on_the_mac_in_the_middle_is_kept(tmp_path):
    """刚把文件给出去，Mac 上又写了一笔：这一批不能按旧的做，两边写的都在。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await link.settle()
        await mac.do(board, {"op": "add", "strokes": [pen("a")]})
        pad.do(board, {"op": "add", "strokes": [pen("b")]})
        loop, left = asyncio.get_running_loop(), ["c"]

        def write_now(method, path):
            if method == "POST" and left:
                op = {"op": "add", "strokes": [pen(left.pop())]}
                asyncio.run_coroutine_threadsafe(mac.do(board, op), loop).result()

        link.trouble = write_now
        assert (await link.sync())["failed"] == {}
        assert ("POST", f"/api/sync/{board}", 409) in link.log
        await link.settle()
        same(await mac.shown(), pad.shown())
        assert {one["id"] for one, _ in pad.shown()[board][1]} == {"a", "b", "c"}

    play(tmp_path, scenario)


def test_open_pages_are_told(tmp_path):
    """两边正开着这块白板的页面马上看到，当前白板和文件夹也跟着。"""

    async def scenario(mac, pad, link):
        board = (await mac.hub.create_board())["id"]
        await mac.hub.move_board(board, "数学")
        await link.settle()
        pad.say({"t": "sel", "board": board})
        assert any(one["t"] == "switch" and one["board"]["id"] == board for one in pad.heard)
        async with mac.client.ws_connect("/ws") as page:
            await page.send_json({"t": "hello", "v": 2, "board": board, "client": "macpage0"})
            assert (await page.receive_json())["t"] == "init"
            await mac.do(board, {"op": "add", "strokes": [pen("a")]})
            pad.do(board, {"op": "add", "strokes": [pen("b")]})
            await link.sync()
            heard = [json.loads(words) for _, words in pad.host.outgoing() if words]
            ops = [one for one in heard if one["t"] == "op"]
            assert [[item["id"] for item in one["op"]["strokes"]] for one in ops] == [["a"]] and ops[0]["src"] == ""
            assert next(one for one in heard if one["t"] == "boards")["folders"] == ["数学"]
            seen = []
            while "b" not in seen:
                msg = await asyncio.wait_for(page.receive_json(), 5)
                seen += [item["id"] for item in (msg.get("op") or {}).get("strokes", [])]
            assert seen == ["a", "b"]

    play(tmp_path, scenario)


@pytest.mark.parametrize("seed", range(SEED, SEED + ROUNDS))
def test_whatever_happens_nothing_written_is_lost(tmp_path, seed):
    rng = random.Random(seed)

    async def scenario(mac, pad, link):
        written, deleted, count = {}, set(), 0
        doc = (await mac.hub.import_doc(pdf(2), "讲义.pdf"))["id"]
        await mac.hub.create_board()
        await link.settle()

        async def on_mac(board):
            nonlocal count
            runtime = await mac.hub.core.load(board)
            ids = list(runtime.strokes)
            kind = rng.choice(["add", "add", "text", "splice", "recolor", "remove", "name", "page", "new", "trash"])
            count += 1
            name = f"m{count}"
            if kind == "new":
                if len(mac.hub.store.list_metas()) < 5:
                    await mac.hub.create_board()
            elif kind == "trash":
                if rng.random() < 0.5:
                    await mac.hub.trash_board(board)
                else:
                    await mac.hub.restore_board(board)
            elif kind == "name":
                await mac.hub.rename_board(board, name)
            elif kind == "page":
                if board == doc and len(models.doc_of(runtime.meta)["pages"]) < 8:
                    await mac.hub.change_doc_pages(board, "insert-after", rng.randrange(2))
            elif ids and kind == "remove":
                gone = rng.sample(ids, 1)
                deleted.update(gone)
                await mac.do(board, {"op": "remove", "ids": gone})
            elif ids and kind == "recolor":
                one = {**runtime.strokes[rng.choice(ids)], "color": f"#{count:06x}"}
                await mac.do(board, {"op": "update", "strokes": [one]})
            elif kind == "splice" and (texts := [i for i in ids if runtime.strokes[i]["tool"] == "text"]):
                one = dict(runtime.strokes[texts[0]])
                at = rng.randint(0, len(one["x"]))
                await mac.do(board, {"op": "update", "strokes": [{**one, "x": one["x"][:at] + name + one["x"][at:]}]})
            else:
                one = text(name, name, count * 9.0) if kind == "text" else pen(name, count, rng.randint(0, 800))
                await mac.do(board, {"op": "add", "strokes": [one]})
                written[name] = board

        def on_pad(board, whole):
            nonlocal count
            ids = {one["id"]: one for one, _ in whole[1]}
            kind = rng.choice(["add", "add", "text", "splice", "remove", "name", "page", "new", "trash"])
            count += 1
            name = f"p{count}"
            if kind == "new":
                if len(pad.boards()) < 5:
                    pad.say({"t": "newboard", "kind": "board"})
            elif kind == "trash":
                pad.say({"t": rng.choice(["delboard", "restore"]), "board": board})
            elif kind == "name":
                pad.say({"t": "rename", "board": board, "name": name})
            elif kind == "page":
                if whole[0]["pages"] and len(whole[0]["pages"]) < 8:
                    body = json.dumps({"action": "insert-after", "page": rng.randrange(2)}).encode()
                    assert pad.host.request("POST", f"/api/board/{board}/pages", body)[0] == 200
            elif ids and kind == "remove":
                gone = rng.choice(list(ids))
                deleted.add(gone)
                pad.do(board, {"op": "remove", "ids": [gone]})
            elif kind == "splice" and (texts := [one for one in ids.values() if one["tool"] == "text"]):
                size = len(texts[0]["x"])
                op = {"op": "splice", "id": texts[0]["id"], "at": rng.randint(0, size), "del": 0, "ins": name}
                pad.do(board, op)
            else:
                one = text(name, name, count * 9.0) if kind == "text" else pen(name, count, rng.randint(0, 800))
                pad.do(board, {"op": "add", "strokes": [one]})
                written[name] = board

        async def forget_unsaved():
            """断电之后两边都没有的，是还没存进文件的那些。"""
            left = {
                one["id"] for side in (await mac.shown(), pad.shown()) for _, items in side.values() for one, _ in items
            }
            for name in [name for name in written if name not in left]:
                del written[name]

        for _ in range(60):
            step = rng.random()
            if step < 0.34:
                await on_mac(rng.choice(mac.hub.store.list_metas())["id"])
            elif step < 0.68:
                shown = pad.shown()
                board = rng.choice(sorted(shown))
                on_pad(board, shown[board])
            elif step < 0.74:
                await mac.hub.core.flush()
            elif step < 0.8:
                pad.host.flush()
            elif step < 0.84:
                await mac.cut()
                await forget_unsaved()
            elif step < 0.88:
                pad.cut()
                await forget_unsaved()
            else:
                hit = rng.randint(1, 12)
                how = rng.choice(["ask", "answer", None])

                def trouble(method, path):
                    nonlocal hit
                    hit -= 1
                    return how if hit == 0 else None

                link.trouble = trouble
                try:
                    await link.sync()
                except Exception as exc:  # noqa: BLE001 - 只认断开的那种
                    assert "连不上" in str(exc), exc
        await link.settle()
        mine, theirs = await mac.shown(), pad.shown()
        same(mine, theirs)
        left = {one["id"] for _, items in mine.values() for one, _ in items}
        assert {name for name in written if name not in deleted} <= left
        # 再开一次还是一样
        await mac.hub.core.flush()
        pad.host.flush()
        await mac.cut()
        pad.cut()
        await link.settle()
        same(await mac.shown(), pad.shown())

    play(tmp_path, scenario)
