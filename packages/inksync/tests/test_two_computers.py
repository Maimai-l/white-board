"""两台电脑用同步盘共享白板：一台开着放在那里，另一台接着写，文件同步过来。谁接着谁要认得出来。

每台电脑一个目录、一个 Hub，「同步」就是把文件从一个目录换到另一个目录。"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
import zlib

import pytest
from helpers import stroke

from inksync import FileStorage, Hub, Principal, models, storage
from inksync.hub import Conn


def unpack(data):
    return json.loads(zlib.decompress(data))


def pack(payload):
    return zlib.compress(json.dumps(payload).encode())


def shifted(name, by=50.0):
    one = stroke(name)
    return {**one, "p": [value + (by if index % 3 == 0 else 0) for index, value in enumerate(one["p"])]}


class Silent:
    async def send_json(self, message):
        pass

    async def close(self, **_options):
        pass


class Computer:
    def __init__(self, root, name):
        self.root, self.name, self.count = root / name, name, 0
        self.path = self.root / "boards" / "q.wbz"
        self.start()

    def start(self):
        self.hub = Hub(FileStorage(self.root), autosave=3600)
        self.conn = Conn(self.hub, f"pad-{self.name}", Silent(), Principal(id=None, local=True, address="127.0.0.1"))
        self.hub.attach(self.conn)

    async def stop(self):
        await self.hub.stop()
        self.hub.storage.close()

    async def show(self):
        assert await self.hub.open(self.conn, "q")

    async def reopen(self):
        """关掉再打开这块白板，看到的是文件里的。"""
        self.hub.forget("q")
        await self.show()

    async def do(self, op):
        self.count += 1
        await self.hub.handle_op(self.conn, "q", op, f"pad-{self.name}-{self.count}")

    async def draw(self, *names):
        for name in names:
            await self.do({"op": "add", "strokes": [stroke(name)]})

    async def look(self, rounds=4):
        for _ in range(rounds):
            self.hub.tick()
            while any(self.hub.runtime(b).saving for b in self.hub.loaded()) or not self.idle():
                await asyncio.sleep(0.001)

    def idle(self):
        return self.hub._check is None or self.hub._check.done()

    @property
    def file(self):
        return self.path.read_bytes()

    def receive(self, data):
        """同步盘把文件换成 ``data``：先写好再替换。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        aside = self.path.with_name("q.sync")
        aside.write_bytes(data)
        os.replace(aside, self.path)

    def boards(self):
        """主文件里的笔画（按 id），和另外多出来的几块各有哪些。"""
        found = {
            p.stem: sorted(s["id"] for s in unpack(p.read_bytes())["strokes"]) for p in self.path.parent.glob("*.wbz")
        }
        return found.pop("q"), sorted(found.values())

    def screen(self):
        runtime = self.hub.runtime("q")
        return runtime.meta, {key: storage.codec.encode_points_b64(one["p"]) for key, one in runtime.strokes.items()}


async def pair(tmp_path, prepare=lambda data: data):
    """``one`` 新建白板写了三笔，``two`` 同步到，两边都开着。"""
    one, two = Computer(tmp_path, "one"), Computer(tmp_path, "two")
    await one.hub.create_board("q", {"name": "数学"})
    await one.show()
    await one.draw("s1", "s2", "s3")
    await one.hub.flush()
    start = prepare(one.file)
    one.receive(start)
    one.hub.forget("q")
    if one.hub.runtime("q") is not None:  # 换掉的那份算接着它的，看过之后才放得下
        await one.look()
    await one.reopen()
    await two.stop()
    two.receive(start)
    two.start()
    await two.show()
    return one, two


def without_numbers(data):
    payload = unpack(data)
    payload.pop("cids")
    return pack(payload)


EDITS = {
    "erase": {"op": "remove", "ids": ["s2"]},
    "clear": {"op": "clear"},
    "move": {"op": "update", "strokes": [shifted("s2")]},
    "background": {"op": "meta", "meta": {"background": {"pattern": "dots"}}},
}


@pytest.mark.parametrize("edit", [*EDITS, "rename", "pages"])
@pytest.mark.parametrize("before", ["numbered", "old-format", "renamed-here"])
def test_what_the_other_computer_did_is_not_undone(tmp_path, before, edit):
    """这台开着没人写，另一台接着改了、同步过来：不能拿这台的旧内容写回去，也不用多出一块。
    最初的文件是旧版本写的（没有编号）、这台最后一步是改名（没有操作编号）时也一样。"""

    async def main():
        one, two = await pair(tmp_path, without_numbers if before == "old-format" else lambda data: data)
        if before == "renamed-here":
            await two.hub.edit_meta("q", {"name": "线性代数"}, touch=False, quiet=True)
            await two.hub.flush()
            one.receive(two.file)
            await one.look()
            await one.reopen()
        if edit == "rename":
            await one.hub.edit_meta("q", {"name": "几何"}, touch=False, quiet=True)
        elif edit == "pages":
            strokes = [{**s, **shifted(s["id"])} for s in await one.hub.strokes("q")]
            await one.hub.replace_board("q", one.hub.board_meta("q"), strokes)
        else:
            await one.do(EDITS[edit])
        await one.hub.flush()
        theirs = one.file
        two.receive(theirs)
        await two.look()
        assert two.file == theirs, "旧内容写回去了"
        await two.stop()
        assert two.file == theirs and two.boards()[1] == []
        await one.stop()

    asyncio.run(main())


@pytest.mark.parametrize("how", ["many-steps", "slow-clock", "seen-on-the-way", "old-app-rename"])
def test_the_other_computer_is_recognised_however_it_went_on(tmp_path, monkeypatch, how):
    """另一台写了很多步（这台的操作编号挤掉了）、钟慢几分钟、中间同步过几次、中间有旧版本的应用改过。"""

    async def main():
        one, two = await pair(tmp_path)
        now = models.now
        if how == "slow-clock":
            monkeypatch.setattr(models, "now", lambda: now() - 300)
        if how == "many-steps":
            monkeypatch.setattr(storage, "MAX_CIDS", 3)
            await one.draw(*(f"n{index}" for index in range(8)))
        if how == "seen-on-the-way":
            monkeypatch.setattr(storage, "MAX_MARKS", 3)  # 编号太多时去掉最早的
            for index in range(6):
                await one.draw(f"n{index}")
                await one.hub.flush()
                two.receive(one.file)
                await two.look()
        if how == "old-app-rename":  # 1.3.1 把不认识的编号照抄，自己改名时不记
            payload = unpack(one.file)
            payload["meta"]["name"] = "几何"
            one.receive(pack(payload))
            await one.look()
            await one.reopen()
        await one.do(EDITS["erase"])
        await one.hub.flush()
        two.receive(one.file)
        await two.look()
        await two.stop()
        assert two.file == one.file and two.boards()[1] == []
        await one.stop()

    asyncio.run(main())


def test_an_old_app_without_numbers_keeps_the_main_file(tmp_path):
    """另一台是不记编号的旧版本：认不出先后，它擦掉的不能回来，这边的另存一块。"""

    async def main():
        one, two = await pair(tmp_path)
        payload = unpack(one.file)
        payload.pop("cids")
        payload["strokes"] = [s for s in payload["strokes"] if s["id"] != "s2"]
        two.receive(pack(payload))
        for _ in range(3):
            await two.look()
        await two.stop()
        assert two.boards() == (["s1", "s3"], [["s1", "s2", "s3"]])
        await one.stop()

    asyncio.run(main())


@pytest.mark.parametrize("restarted", [False, True])
def test_an_old_branch_arriving_late_does_not_replace_what_was_done_here(tmp_path, restarted):
    """这台整块换过内容（文档板插入空白页，没有操作编号）、存好了，可能还重开过；另一台断网时在更早的一份上
    写了一笔，晚些才同步过来。两边的都要在。"""

    async def main():
        one, two = await pair(tmp_path)
        strokes = [{**s, **shifted(s["id"])} for s in await two.hub.strokes("q")]
        await two.hub.replace_board("q", two.hub.board_meta("q"), strokes)
        await two.hub.flush()
        if restarted:
            await two.stop()
            two.start()
            await two.show()
        await one.draw("x1")
        await one.hub.flush()
        two.receive(one.file)
        await two.look()
        await two.stop()
        assert two.boards() == (["s1", "s2", "s3", "x1"], [["s1", "s2", "s3"]])
        (kept,) = [p for p in two.path.parent.glob("*.wbz") if p != two.path]
        saved = unpack(kept.read_bytes())["strokes"]
        assert [s["p"] for s in saved] == [storage.codec.encode_points_b64(s["p"]) for s in strokes]
        await one.stop()

    asyncio.run(main())


@pytest.mark.parametrize("edit", [*EDITS, "rename"])
@pytest.mark.parametrize("when", ["open", "stop", "next-change"])
@pytest.mark.parametrize("numbered", [True, False])
def test_an_old_file_does_not_undo_what_was_done_here(tmp_path, edit, when, numbered):
    """文件被换成更早的一份：擦掉的、清空的、换的底纹、改的名字都不退回去。那份里有这里没有的才另存。"""

    async def main():
        one, two = await pair(tmp_path)
        await two.stop()
        old = one.file if numbered else without_numbers(one.file)
        if not numbered:  # 最初的文件是旧版本写的，这一份是从它接着改的
            one.receive(old)
            await one.look()
            await one.reopen()
        if edit == "rename":
            await one.hub.edit_meta("q", {"name": "几何"}, touch=False, quiet=True)
        else:
            await one.do(EDITS[edit])
        await one.hub.flush()
        meta, strokes = one.screen()
        one.receive(old)
        if when == "next-change":
            await one.draw("s4")
            meta, strokes = one.screen()
        if when != "stop":
            await one.look()
        await one.stop()
        one.start()
        await one.show()
        assert one.screen() == (meta, strokes)
        assert one.boards()[1] == ([] if edit in ("background", "rename") else [["s1", "s2", "s3"]])
        await one.stop()

    asyncio.run(main())


def test_an_old_file_from_an_app_that_only_numbers_steps_is_recognised(tmp_path):
    """1.3.1 只记操作编号：编号是这边的前面一段，就是旧的。"""

    async def main():
        one, two = await pair(tmp_path)
        await two.stop()
        old = unpack(one.file)
        old["cids"] = [c for c in old["cids"] if not storage.MARK_RE.fullmatch(c)][:-1]
        old["strokes"].pop()
        await one.do(EDITS["erase"])
        await one.hub.flush()
        one.receive(pack(old))
        await one.look()
        assert one.boards() == (["s1", "s3"], [["s1", "s2"]])
        await one.stop()

    asyncio.run(main())


def test_a_step_number_that_looks_like_a_version_is_not_stored(tmp_path):
    """设备自己编的编号和版本编号一个样子：照样做，但不记进文件，免得认错先后。"""

    async def main():
        one, two = await pair(tmp_path)
        await one.hub.handle_op(one.conn, "q", {"op": "add", "strokes": [stroke("s4")]}, "@abcdefghijkl")
        await one.hub.flush()
        assert "@abcdefghijkl" not in unpack(one.file)["cids"] and one.boards()[0] == ["s1", "s2", "s3", "s4"]
        await one.stop()
        await two.stop()

    asyncio.run(main())


def test_a_moved_stroke_only_kept_in_the_copy_is_not_overwritten(tmp_path):
    """这边挪过的一笔只剩另存的那块里有：别处又来一份，同一笔位置不同，不能合并进去盖掉。"""

    async def main():
        one, two = await pair(tmp_path)
        await two.do(EDITS["move"])
        await two.hub.flush()
        moved = unpack(two.file)["strokes"][1]
        await one.draw("x1")
        await one.hub.flush()
        two.receive(one.file)
        await two.look()
        await two.reopen()
        await two.draw("y1")
        await one.draw("x2")
        await one.hub.flush()
        two.receive(one.file)
        await two.look()
        await two.stop()
        await one.stop()
        files = [unpack(p.read_bytes())["strokes"] for p in two.path.parent.glob("*.wbz")]
        assert any(moved in strokes for strokes in files)
        assert {s["id"] for strokes in files for s in strokes} == {"s1", "s2", "s3", "x1", "x2", "y1"}

    asyncio.run(main())


def test_a_version_the_other_computer_already_kept_is_not_stored_again(tmp_path):
    """两台同时写：``one`` 存盘时发现文件换成了 ``two`` 写的，另存了一块，再写自己的。两个文件都同步到 ``two`` 之后，
    ``two`` 要知道自己写的已经留好了，不能再另存一块：白板库里一共两块，不是三块。"""

    async def main():
        one, two = await pair(tmp_path)
        await two.draw("y1")
        await two.hub.flush()
        await one.draw("x1")
        one.receive(two.file)
        await one.hub.flush()
        everything = (["s1", "s2", "s3", "x1"], [["s1", "s2", "s3", "y1"]])
        assert one.boards() == everything
        for path in one.path.parent.glob("*.wbz"):
            if path != one.path:
                (two.path.parent / path.name).write_bytes(path.read_bytes())
        two.receive(one.file)
        for _ in range(3):
            await two.look()
        await two.stop()
        assert two.boards() == everything
        await one.stop()

    asyncio.run(main())


# ------------------------------------------------------------ 随机


STEPS = ["draw", "draw", "erase", "move", "background", "rename", "pages", "sync", "sync", "restart", "look"]
ROUNDS = range(int(os.environ.get("STORAGE_ROUNDS", 25)))


async def step(kind, computer, names, chance):
    here = list(computer.hub.runtime("q").strokes)
    if kind == "draw":
        names.append(f"n{len(names)}")
        await computer.draw(names[-1])
    elif kind == "erase" and here:
        await computer.do({"op": "remove", "ids": [chance.choice(here)]})
    elif kind == "move" and here:
        await computer.do({"op": "update", "strokes": [shifted(chance.choice(here), chance.random() * 90)]})
    elif kind == "background":
        await computer.do({"op": "meta", "meta": {"background": {"pattern": chance.choice(["dots", "grid", "lines"])}}})
    elif kind == "rename":
        await computer.hub.edit_meta("q", {"name": f"r{chance.random()}"}, touch=False, quiet=True)
    elif kind == "pages":
        strokes = [{**s, **shifted(s["id"], chance.random() * 90)} for s in await computer.hub.strokes("q")]
        await computer.hub.replace_board("q", computer.hub.board_meta("q"), strokes)
    elif kind == "restart":
        await computer.stop()
        computer.start()
        await computer.show()
    elif kind == "look":
        await computer.look(1)


@pytest.mark.parametrize("old_app", [False, True])
def test_taking_turns_never_undoes_or_multiplies_anything(tmp_path, old_app):
    """两台轮着用：一台写，写的随时同步到另一台，另一台一直开着；换人之前把白板重新打开。
    两边始终只有一块，内容就是最后写的那份。``old_app``：最初的文件是旧版本写的。"""

    async def play(seed):
        chance, names, log = random.Random(seed), [], []
        one, two = await pair(tmp_path / f"{old_app}{seed}", without_numbers if old_app else lambda data: data)
        writer, other = one, two
        for _ in range(40):
            kind = chance.choice([*STEPS, "switch"])
            log.append(kind)
            if kind in ("sync", "switch"):
                await writer.hub.flush()
                other.receive(writer.file)
                await other.look(chance.randrange(3))
            else:
                await step(kind, writer, names, chance)
            if kind == "switch":
                await other.look()
                await other.reopen()
                writer, other = other, writer
        await writer.hub.flush()
        other.receive(writer.file)
        await other.look()
        wanted = writer.screen()
        await one.stop()
        await two.stop()
        assert one.file == two.file and one.boards()[1] == two.boards()[1] == [], f"种子 {seed}：{log}"
        writer.start()
        await writer.show()
        assert writer.screen() == wanted, f"种子 {seed}：{log}"
        await writer.stop()

    for seed in ROUNDS:
        asyncio.run(play(seed))


def test_writing_on_both_at_once_loses_nothing(tmp_path):
    """两台同时写，同步盘先到先得（撞上时留下一份冲突副本），偶尔又把更早的一份放回来。写过、没人擦掉的
    每一笔最后都在某个文件里，两台也不会没完没了地互相换。"""

    async def play(seed):
        chance, names, log = random.Random(seed), [], []
        both = await pair(tmp_path / str(seed))
        shared, spare = both[0].file, []
        erased = set()
        for _ in range(40):
            kind, here = chance.choice([*STEPS, "echo"]), chance.choice(both)
            log.append((kind, here.name))
            if kind == "sync":
                await here.hub.flush()
                shared = sync(both, here, shared, spare)
            elif kind == "echo" and here.hub.runtime("q").dirty is False and here.file in (shared, *spare):
                here.receive(chance.choice([shared, *spare]))
            elif kind != "echo":
                before = set(here.hub.runtime("q").strokes)
                await step(kind, here, names, chance)
                if kind == "erase":
                    erased |= before - set(here.hub.runtime("q").strokes)
        for _ in range(6):
            for here in both:
                await here.look()
                shared = sync(both, here, shared, spare)
        settled = [here.file for here in both]
        for here in both:
            await here.look()
        assert [here.file for here in both] == settled, f"种子 {seed}：还在互相换"
        for here in both:
            await here.stop()
        files = [p.read_bytes() for here in both for p in here.path.parent.glob("*.wbz")] + spare
        found = {s["id"] for data in files for s in unpack(data)["strokes"]}
        assert {"s1", "s2", "s3", *names} - erased <= found, f"种子 {seed}：{log}"

    def sync(both, here, shared, spare):
        there = both[1] if here is both[0] else both[0]
        if here.file == shared:
            return shared
        if there.file not in (shared, here.file):
            spare.append(there.file)  # 冲突副本
        spare.append(shared)
        there.receive(here.file)
        return here.file

    for seed in ROUNDS:
        asyncio.run(play(seed))


def test_a_file_swapped_right_after_writing_is_noticed(tmp_path, monkeypatch):
    """刚换上去，同步盘马上又换成它的：不能把那份当成自己写的，下次保存就盖掉了。"""

    async def main():
        one, two = await pair(tmp_path)
        await two.stop()
        theirs = unpack(one.file)
        theirs["strokes"].append({**theirs["strokes"][0], "id": "theirs"})
        replace = os.replace

        def swapped(source, target, **options):
            replace(source, target, **options)
            if str(target) == str(one.path) and not str(source).endswith(".sync"):
                monkeypatch.undo()
                one.receive(pack(theirs))

        await one.draw("s4")
        monkeypatch.setattr(storage.os, "replace", swapped)
        await one.hub.flush()
        await one.draw("s5")
        await one.look()
        await one.stop()
        main_file, others = one.boards()
        assert "s5" in main_file and any("theirs" in strokes for strokes in [main_file, *others])

    asyncio.run(main())


@pytest.mark.parametrize("moment", ["before", "during"])
def test_unlocking_just_as_the_file_is_back_shows_its_content(tmp_path, monkeypatch, moment):
    """文件只下载了一半，只读地开着；刚下载完就点「仍然编辑」：读出来的是完整的，不是一块空的。"""

    async def main():
        one, two = await pair(tmp_path)
        await one.stop()
        whole = two.file
        await two.stop()
        two.receive(whole[:-20])
        two.start()
        await two.show()
        assert two.hub.runtime("q").locked
        if moment == "before":
            two.receive(whole)
        else:
            backup = two.hub.storage.backup_file

            def late(board_id):
                monkeypatch.undo()
                two.receive(whole)
                return backup(board_id)

            monkeypatch.setattr(two.hub.storage, "backup_file", late)
        assert await two.hub.unlock("q")
        await two.draw("s4")
        await two.look()
        await two.stop()
        assert two.boards() == (["s1", "s2", "s3", "s4"], [])

    asyncio.run(main())
