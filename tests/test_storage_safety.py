"""内容不能悄悄丢（docs/backlog/033-silent-data-loss.md 的 A4 到 A7、A14）：从应用外面看。

存储自己的细节在 packages/inksync/tests/test_storage.py 和 test_dirlock.py。
"""

from __future__ import annotations

import asyncio
import errno
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from contextlib import asynccontextmanager
from pathlib import Path

import inksync.storage
import pytest
from aiohttp.test_utils import TestClient, TestServer

from whiteboard.config import Config
from whiteboard.hub import Hub
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import FILE_VERSION, BoardStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "compat"


def stroke(stroke_id):
    return {"id": stroke_id, "tool": "pen", "color": "#1f2937", "w": 4, "p": [0, 0, 0.5, 5, 5, 0.6]}


def read(path):
    return json.loads(zlib.decompress(path.read_bytes()))


def ids(path):
    return [s["id"] for s in read(path)["strokes"]]


@asynccontextmanager
async def running(tmp_path):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    client = TestClient(TestServer(create_app(config)))
    await client.start_server()
    try:
        yield client
    finally:
        await client.close()


async def connect(client):
    ws = await client.ws_connect("/ws")
    await ws.send_json({"t": "hello", "role": "mac", "client": "mac-1"})
    return ws, await ws.receive_json(timeout=5)


async def write(ws, cid, stroke_id):
    await ws.send_json({"t": "op", "cid": cid, "op": {"op": "add", "strokes": [stroke(stroke_id)]}})
    while True:
        message = await ws.receive_json(timeout=5)
        if message.get("t") == "ack" and message["cid"] == cid:
            return message


async def save_now(client, board):
    """下载白板文件之前服务端会先存盘。"""
    async with client.get(f"/api/export/{board}?format=wbz") as reply:
        await reply.read()


async def names(client):
    return {b["name"]: b["id"] for b in (await (await client.get("/api/boards")).json())["boards"]}


def test_a_second_app_on_the_same_directory_does_not_start(tmp_path):
    """第二个进程说明原因后退出，第一个照常；第一个退出以后就能打开。"""
    data = tmp_path / "data"
    env = {**os.environ, "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "xdg"), "PYTHONUNBUFFERED": "1"}

    def start():
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        options = ["--headless", "--no-mdns", "--no-bonjour", "--port", str(port), "--data-dir", str(data)]
        process = subprocess.Popen(
            [sys.executable, "run.py", *options],
            cwd=ROOT,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        return process, port

    def wait_ready(process):
        limit = threading.Timer(60, process.kill)  # 起不来时读输出会一直等
        limit.start()
        try:
            for line in process.stdout:
                if line.startswith("按 Ctrl+C"):
                    return
        finally:
            limit.cancel()
        raise AssertionError("没有启动")

    first, port = start()
    try:
        wait_ready(first)
        second, _ = start()
        try:
            output, _ = second.communicate(timeout=60)
        finally:
            second.kill()
        assert second.returncode != 0 and "这些白板正在别处打开" in output
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/boards", timeout=5) as reply:
            assert reply.status == 200
    finally:
        first.kill()
        first.communicate()
    third, _ = start()
    try:
        wait_ready(third)
    finally:
        third.kill()
        third.communicate()


def test_a_board_changed_by_another_program_while_open_keeps_both(tmp_path):
    async def main():
        async with running(tmp_path) as client:
            ws, init = await connect(client)
            board = init["board"]["id"]
            await write(ws, "c1", "first")
            await ws.send_json({"t": "rename", "board": board, "name": "线性代数"})
            await write(ws, "c2", "second")
            path = tmp_path / "data" / "boards" / f"{board}.wbz"
            await save_now(client, board)
            assert ids(path) == ["first", "second"]
            data = read(path)
            data["strokes"][1]["id"] = "from-sync"  # 同步盘换成了另一台电脑上的那份
            path.write_bytes(zlib.compress(json.dumps(data).encode()))
            await write(ws, "c3", "third")
            await save_now(client, board)
            assert ids(path) == ["first", "second", "third"]
            found = await names(client)
            assert found.pop("线性代数") == board
            ((name, other),) = found.items()
            assert name.startswith("线性代数 在别处改过的版本")
            assert ids(path.with_name(f"{other}.wbz")) == ["first", "from-sync"]
            await ws.close()

    asyncio.run(main())


def pdf_bytes():
    pypdfium2 = pytest.importorskip("pypdfium2")
    document = pypdfium2.PdfDocument.new()
    document.new_page(300, 400)
    document.new_page(400, 300)
    out = io.BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


@pytest.mark.parametrize("version", [None, FILE_VERSION + 1])
def test_the_other_version_of_a_document_has_its_own_original(tmp_path, version):
    """文档板另存的那份自己带着原件：看得到页、导得出 PDF，原来那块彻底删除之后也一样。

    ``version``：别处那份是更新版本的应用写的（本机以只读打开它）。"""

    async def main():
        async with running(tmp_path) as client:
            uploaded = await client.post("/api/doc?name=讲义.pdf", data=pdf_bytes())
            board = (await uploaded.json())["board"]["id"]
            ws, init = await connect(client)
            assert init["board"]["id"] == board
            await write(ws, "c1", "first")
            await save_now(client, board)
            path = tmp_path / "data" / "boards" / f"{board}.wbz"
            data = read(path)
            data["strokes"][0]["id"] = "from-sync"
            if version is not None:
                data["v"] = version
            path.write_bytes(zlib.compress(json.dumps(data).encode()))
            await write(ws, "c2", "second")
            await save_now(client, board)
            found = await names(client)
            ((name, other),) = [item for item in found.items() if "在别处改过的版本" in item[0]]
            assert name.startswith("讲义 ")

            async def works():
                for index in (0, 1):
                    page = await client.get(f"/api/doc/{other}/{index}?w=320")
                    assert page.status == 200 and page.content_type.startswith("image/")
                exported = await client.get(f"/api/export/{other}")
                assert exported.status == 200 and (await exported.read()).startswith(b"%PDF")

            await works()
            await ws.send_json({"t": "delboard", "board": board})
            await ws.send_json({"t": "purge", "board": board})
            await ws.send_json({"t": "ping", "ts": 1})
            while (await ws.receive_json(timeout=5)).get("t") != "pong":
                pass
            assert not path.exists() and (await client.get(f"/api/doc/{board}/0?w=320")).status == 404
            await works()
            await ws.close()
            # 打开另一份：页面上每一页的图片地址都取得到
            ws = await client.ws_connect("/ws")
            await ws.send_json({"t": "hello", "v": 2, "client": "mac-2", "board": other})
            shown = await ws.receive_json(timeout=5)
            assert shown["board"]["id"] == other and len(shown["board"]["layers"]) == 2
            for layer in shown["board"]["layers"]:
                assert (await client.get(layer["src"].replace("{w}", "320"))).status == 200
            await ws.close()

    asyncio.run(main())


@pytest.fixture
def changed_document(tmp_path):
    """一块文档板，文件在别处多了一笔，下次保存要另存。"""
    store = BoardStore(tmp_path)
    meta = store.import_doc(pdf_bytes(), "讲义.pdf")
    store.save_board(meta, [stroke("s1")])
    change(store.core.board_path(meta["id"]), "theirs")
    yield store, meta
    store.core.close()


def originals(store):
    return sorted(path.stem for path in store.docs_dir.iterdir())


def no_links(*_args, **_kwargs):
    raise OSError(errno.EPERM, "这个磁盘没有硬链接")


def full(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, "磁盘满")


def test_the_other_version_of_a_document_takes_no_extra_space(changed_document):
    store, meta = changed_document
    store.save_board(meta, [])
    (copy,) = store.core.take_copies()
    assert os.path.samefile(store.doc_path(copy["id"]), store.doc_path(meta["id"]))


def test_a_full_disk_leaves_no_original_without_a_board(changed_document, monkeypatch):
    """另存的那份写不下：这次不保存，也不留下没有主人的原件；腾出空间之后照常存上。"""
    store, meta = changed_document
    with monkeypatch.context() as patch:
        patch.setattr("inksync.storage.atomic_write", full)
        for _ in range(2):
            with pytest.raises(OSError):
                store.save_board(meta, [])
    assert originals(store) == [meta["id"]] and store.core.take_copies() == []
    store.save_board(meta, [])
    (copy,) = store.core.take_copies()
    assert originals(store) == sorted([meta["id"], copy["id"]])


@pytest.mark.parametrize("step", ["original", "board"])
def test_a_document_that_cannot_have_its_own_original_uses_the_first_one(changed_document, monkeypatch, caplog, step):
    """原件放不下，或者放好之后白板文件写不进去：不留下原件，也不留下半份，页面仍然取原来那块的。"""
    store, meta = changed_document
    if step == "original":

        def half(_source, target):
            Path(target).write_bytes(b"%PDF half")
            full()

        monkeypatch.setattr("whiteboard.store.os.link", no_links)
        monkeypatch.setattr("whiteboard.store.shutil.copyfile", half)
    else:
        write_file = inksync.storage.atomic_write
        monkeypatch.setattr(
            "inksync.storage.atomic_write",
            lambda path, data: full() if path.exists() else write_file(path, data),
        )
    store.save_board(meta, [])
    assert originals(store) == [meta["id"]] and "磁盘满" in caplog.text
    (copy,) = store.core.take_copies()
    assert copy["layers"] == meta["layers"] == read(store.core.board_path(copy["id"]))["meta"]["layers"]
    assert ids(store.core.board_path(copy["id"])) == ["s1", "theirs"]


def test_other_boards_are_saved_while_a_large_original_is_copied(changed_document, monkeypatch):
    store, meta = changed_document
    other, copyfile, saved = store.create_board("别的", make_current=False), shutil.copyfile, []

    def slow(source, target):
        writing = threading.Thread(target=lambda: saved.append(store.core.write_file(other, [])), daemon=True)
        writing.start()
        writing.join(5)
        assert saved
        copyfile(source, target)

    monkeypatch.setattr("whiteboard.store.os.link", no_links)
    monkeypatch.setattr("whiteboard.store.shutil.copyfile", slow)
    store.save_board(meta, [])
    (copy,) = store.core.take_copies()
    assert saved and store.doc_path(copy["id"]).read_bytes() == store.doc_path(meta["id"]).read_bytes()


def test_a_document_is_not_deleted_while_the_other_version_needs_its_original(changed_document, monkeypatch):
    store, meta = changed_document
    monkeypatch.setattr("whiteboard.store.os.link", no_links)
    monkeypatch.setattr("whiteboard.store.shutil.copyfile", full)
    with pytest.raises(OSError):
        store.delete_board(meta["id"])
    assert originals(store) == [meta["id"]] and store.core.board_path(meta["id"]).exists()


@pytest.mark.parametrize("opened", [True, False])
def test_a_board_whose_file_is_away_is_not_changed_only_in_the_list(tmp_path, opened):
    """文件不在的时候改名、移进回收站都写不进去：要说没改成，不能只改列表，文件一回来又变回去。"""

    async def main():
        store = BoardStore(tmp_path)
        board = store.create_board("线性代数", make_current=False)["id"]
        path = store.core.board_path(board)
        store.save_board(store.get_meta(board), [stroke("s1")])
        hub, away = Hub(store, autosave=0.01), path.with_suffix(".away")
        path.rename(away)
        if opened:
            await hub.core.load(board)
        assert not await hub.rename_board(board, "改了名")
        assert not await hub.trash_board(board)
        assert store.get_meta(board)["name"] == "线性代数" and not hub.is_trashed(board)
        away.rename(path)
        hub.core.start()
        while not await hub.trash_board(board):
            await asyncio.sleep(0.01)
        assert await hub.empty_trash() == 1
        assert not [m["name"] for m in store.list_metas() if "线性代数" in m["name"]] and not path.exists()
        await hub.stop()
        store.core.close()

    asyncio.run(asyncio.wait_for(main(), 20))


def test_a_rename_just_as_the_board_is_read_is_kept(tmp_path, monkeypatch):
    """白板的文件刚读完、还没装进内存时改名（033 的 A5 剩下的一小段）：名字留着，不会被读进来的那份盖掉。"""

    async def main():
        store = BoardStore(tmp_path)
        board = store.create_board("线性代数", make_current=False)["id"]
        store.save_board(store.get_meta(board), [stroke("s1")])
        hub, read, go_on = Hub(store, autosave=0.01), threading.Event(), threading.Event()
        read_file = store.core.read_file

        def slowly(board_id):
            result = read_file(board_id)
            read.set()
            go_on.wait(5)
            return result

        monkeypatch.setattr(store.core, "read_file", slowly)
        opening = asyncio.create_task(hub.core.load(board))
        await asyncio.to_thread(read.wait, 5)
        renaming = asyncio.create_task(hub.rename_board(board, "高等代数"))
        await asyncio.sleep(0.05)
        go_on.set()
        assert await renaming and await opening is not None
        await hub.core.flush()
        assert hub.core.board_meta(board)["name"] == "高等代数"
        assert BoardStore(tmp_path).get_meta(board)["name"] == "高等代数"

    asyncio.run(main())


@pytest.mark.parametrize("change", ["rename", "delete"])
@pytest.mark.parametrize("others", [0, 1])
def test_a_folder_keeps_the_board_whose_file_is_away(tmp_path, change, others):
    """文件夹改名、删除时有一块白板的文件不在：它留在原来的文件夹里，文件夹也留着，重启后还是这样。
    别的白板照常改；一块都改不了就什么也不变。"""

    async def main():
        async with running(tmp_path) as client:
            hub = client.app[HUB_KEY]
            hub.create_folder("数学")
            away = (await hub.create_board(folder="数学", name="甲"))["id"]
            for index in range(others):
                await hub.create_board(folder="数学", name=f"乙{index}")
            await hub.core.flush()
            hub.core.forget(away)
            aside = tmp_path / "aside"
            path = hub.store.core.board_path(away)
            path.rename(aside)
            if change == "rename":
                assert await hub.rename_folder("数学", "高数") is bool(others)
                wanted = {"高数": others, "数学": 1} if others else {"数学": 1}
            else:
                assert await hub.delete_folder("数学") is bool(others)
                wanted = {"数学": 1}
            assert shown(hub) == wanted
            aside.rename(path)
        async with running(tmp_path) as client:
            assert shown(client.app[HUB_KEY]) == wanted

    def shown(hub):
        payload = hub.boards_payload()
        inside = [board["data"].get("folder") for board in payload["boards"]]
        return {name: inside.count(name) for name in payload["folders"]}

    asyncio.run(main())


@pytest.mark.parametrize("restarted", [False, True])
@pytest.mark.parametrize("ours", [False, True], ids=["only-theirs", "both"])
def test_blank_pages_inserted_on_either_computer_are_kept(tmp_path, ours, restarted):
    """两台电脑开着同一份 PDF。只有另一台插入了空白页：同步过来不能被这台的旧内容盖掉。
    这台也插入过：两边的页都在，一份是另存的。"""

    async def main():
        one = tmp_path / "one"
        store = BoardStore(one)
        board = store.import_doc(pdf_bytes(), "讲义.pdf")["id"]
        store.core.close()
        shutil.copytree(one, tmp_path / "two")
        here, there = Hub(BoardStore(one)), Hub(BoardStore(tmp_path / "two"))
        path, other = (hub.store.core.board_path(board) for hub in (here, there))
        await here.core.load(board)
        if ours:
            await here.change_doc_pages(board, "insert-before", 0)
            await here.change_doc_pages(board, "insert-before", 0)
            await here.core.flush()
        if restarted:
            await close(here)
            here = Hub(BoardStore(one))
            await here.core.load(board)
        await there.core.load(board)
        before = pages(other)
        await there.change_doc_pages(board, "insert-after", 0)
        await close(there)
        aside = tmp_path / "sync"
        shutil.copy(other, aside)
        os.replace(aside, path)
        for _ in range(3):
            here.core.tick()
            await here.core._check
        await close(here)
        found = sorted(pages(p) for p in path.parent.glob("*.wbz") if "doc" in read(p)["meta"]["data"])
        assert pages(path) == before + 1 and found == [before + 1, before + 2][: 1 + ours]

    async def close(hub):
        await hub.core.stop()
        hub.store.core.close()

    def pages(path):
        return len(read(path)["meta"]["data"]["doc"]["pages"])

    asyncio.run(main())


def test_the_page_is_told_when_a_rename_did_not_happen(tmp_path):
    async def main():
        async with running(tmp_path) as client:
            ws, init = await connect(client)
            board = init["board"]["id"]
            other = client.app[HUB_KEY].store.create_board("线性代数", make_current=False)["id"]
            path = tmp_path / "data" / "boards" / f"{other}.wbz"
            path.rename(tmp_path / "aside")
            await ws.send_json({"t": "rename", "board": other, "name": "改了名"})
            while (message := await ws.receive_json(timeout=5)).get("t") != "boards":
                pass
            assert {m["id"]: m["name"] for m in message["boards"]}[other] == "线性代数" and board != other
            await ws.close()

    asyncio.run(main())


def test_the_other_version_shows_up_in_the_library_by_itself(tmp_path):
    """别处改过的那份另存之后，白板列表马上发给开着的页面。"""

    async def main():
        async with running(tmp_path) as client:
            ws, init = await connect(client)
            board = init["board"]["id"]
            await write(ws, "c1", "first")
            await save_now(client, board)
            path = tmp_path / "data" / "boards" / f"{board}.wbz"
            change(path, "from-sync")
            await write(ws, "c2", "second")
            while (message := await ws.receive_json(timeout=10)).get("t") != "boards":
                pass
            assert [m for m in message["boards"] if "在别处改过的版本" in m["name"]]
            await ws.close()

    asyncio.run(main())


def test_a_board_whose_file_is_away_opens_read_only(tmp_path):
    """服务开着、白板不在内存里时，文件被移走：说明原因，不拿空板盖过去。"""
    store = BoardStore(tmp_path / "data")
    board = store.current_id
    path = store.core.board_path(board)
    store.core.close()

    async def main():
        async with running(tmp_path) as client:
            path.rename(tmp_path / "aside")
            ws, init = await connect(client)
            assert init["locked"]["reason"] == "missing"
            await write(ws, "c1", "lost")
            await save_now(client, board)
            assert not path.exists()
            await ws.close()

    asyncio.run(main())
    assert not path.exists()  # 退出时的保存也不写


def test_renaming_after_an_unreadable_start_keeps_folder_and_pages(tmp_path, monkeypatch):
    store = BoardStore(tmp_path)
    canvas = {"mode": "fixed", "width": 600, "height": 800}
    board = store.create_board("讲义", canvas=canvas, data={"folder": "数学"})["id"]
    store.core.close()
    (tmp_path / "index.sqlite").unlink()

    real = Path.read_bytes

    def broken(self):
        if self.suffix == ".wbz":
            raise PermissionError(13, "暂时读不出")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", broken)
    BoardStore(tmp_path).core.close()
    monkeypatch.undo()

    store = BoardStore(tmp_path)
    assert store.rename_board(board, "改名")
    meta = read(store.core.board_path(board))["meta"]
    assert meta["name"] == "改名" and meta["data"] == {"folder": "数学"}
    assert (meta["canvas"]["mode"], meta["canvas"]["height"]) == ("fixed", 800)


# 从 1.0.x 迁移：第 N 次替换或移动文件时把进程杀掉，再打开，结果要和一次做完的一样
MIGRATE = """
import os, signal, sys
sys.path[:0] = sys.argv[1].split(os.pathsep)
from pathlib import Path
left = int(sys.argv[3])

def dying(real):
    def call(*args, **kwargs):
        global left
        left -= 1
        if left == 0:
            os.kill(os.getpid(), signal.SIGKILL)
        return real(*args, **kwargs)
    return call

for name in ("replace", "rename"):
    setattr(os, name, dying(getattr(os, name)))
from whiteboard.store import BoardStore
BoardStore(sys.argv[2])
"""


def old_directory(target):
    """1.0.x 的存储目录：有空文件夹、排过序、当前白板不是第一块，还有一块属于应用的白板。"""
    shutil.copytree(FIXTURE / "data", target)
    index = json.loads((target / "index.json").read_text("utf-8"))
    index["boards"].reverse()
    index["folders"].append("空的")
    index["current"] = index["boards"][-1]["id"]
    (target / "index.json").write_text(json.dumps(index), "utf-8")
    meta = {"id": "appboard0001", "name": "题", "kind": "board", "app": "qb", "created": 1, "updated": 2}
    payload = {"v": 1, "meta": meta, "strokes": []}
    (target / "boards" / "appboard0001.wbz").write_bytes(zlib.compress(json.dumps(payload).encode()))


def state(data):
    store = BoardStore(data)
    try:
        apps = sorted(p.name for p in (data / "spaces" / "qb" / "boards").glob("*.wbz"))
        return [m["id"] for m in store.list_metas()], store.order(), store.folders(), store.current_id, apps
    finally:
        store.core.close()


def test_a_migration_that_was_killed_is_finished_on_the_next_start(tmp_path):
    old_directory(tmp_path / "whole")
    expected = state(tmp_path / "whole")
    assert "空的" in expected[2] and expected[4] == ["appboard0001.wbz"]

    paths = os.pathsep.join([str(ROOT), str(ROOT / "packages" / "inksync")])
    kills = 0
    while True:
        data = tmp_path / f"killed-{kills + 1}"
        old_directory(data)
        done = subprocess.run([sys.executable, "-c", MIGRATE, paths, str(data), str(kills + 1)], timeout=60)
        if done.returncode == 0:
            break
        assert done.returncode == -signal.SIGKILL
        kills += 1
        assert state(data) == expected, f"第 {kills} 步被杀"
        assert not (data / "index.json").exists()
    assert kills >= 4  # 排序、文件夹、当前白板、index.json 改名，至少这几步都试过


def test_a_migration_stopped_by_a_full_disk_is_finished_on_the_next_start(tmp_path, monkeypatch):
    old_directory(tmp_path / "whole")
    expected = state(tmp_path / "whole")
    old_directory(tmp_path / "full")

    def full(_fd):
        raise OSError(28, "磁盘满")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        BoardStore(tmp_path / "full")
    monkeypatch.undo()
    assert state(tmp_path / "full") == expected


def test_a_killed_app_leaves_no_partial_originals_or_thumbnails(tmp_path):
    """缩略图和文档原件写到一半被杀，下次启动时清掉半截的文件。"""
    script = (
        "import os, signal, sys\nfrom pathlib import Path\nfrom whiteboard.store import BoardStore, atomic_write\n"
        "BoardStore(sys.argv[1])\nos.fsync = lambda fd: os.kill(os.getpid(), signal.SIGKILL)\n"
        "atomic_write(Path(sys.argv[1]) / sys.argv[2], b'x' * 1000)\n"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), *sys.path])}
    for name in ("docs/a.pdf", "thumbs/a.png"):
        subprocess.run([sys.executable, "-c", script, str(tmp_path), name], env=env, timeout=60)
        assert len(list((tmp_path / name).parent.glob(".tmp*"))) == 1
    BoardStore(tmp_path).core.close()
    assert not list(tmp_path.rglob(".tmp*"))


def test_devices_are_not_told_where_the_files_are(tmp_path, caplog):
    """白板打不开时，发给设备的原因里没有这台电脑上的路径；日志里有。"""

    async def main():
        async with running(tmp_path) as client:
            ws, init = await connect(client)
            board = init["board"]["id"]
            await write(ws, "c1", "first")
            await save_now(client, board)
            await ws.close()
        path = tmp_path / "data" / "boards" / f"{board}.wbz"
        path.unlink()
        path.mkdir()  # 名字还在，内容读不到
        async with running(tmp_path) as client:
            ws = await client.ws_connect("/ws")
            await ws.send_json({"t": "hello", "v": 2, "client": "pad-1", "board": board})
            locked = (await ws.receive_json(timeout=5))["locked"]
            await ws.close()
        assert locked["reason"] == "unreadable" and locked["detail"]
        assert str(tmp_path) not in json.dumps(locked, ensure_ascii=False) and str(path) in caplog.text

    asyncio.run(main())


# ------------------------------------------------------------ 回收站


def change(path, *strokes, **data):
    """在另一台电脑上改了这块白板：加几笔，改 ``meta.data`` 里的几项（None 是去掉）。"""
    payload = read(path)
    payload["strokes"] += [{**payload["strokes"][0], "id": stroke, "n": 9} for stroke in strokes]
    for key, value in data.items():
        payload["meta"]["data"].pop(key, None)
        if value is not None:
            payload["meta"]["data"][key] = value
    aside = path.with_name(path.name + ".sync")
    aside.write_bytes(zlib.compress(json.dumps(payload).encode()))
    os.replace(aside, path)


LINE = {"id": "a", "tool": "pen", "color": "#111111", "w": 3.0, "n": 0, "p": [0.0, 0.0, 0.5, 5.0, 5.0, 0.5]}
MONTH = 31 * 86400


def with_a_board(tmp_path):
    store = BoardStore(tmp_path)
    meta = store.create_board("线性代数", make_current=False)
    store.save_board(meta, [LINE])
    return store, meta["id"], store.core.board_path(meta["id"])


def test_a_board_restored_from_the_trash_is_not_deleted_later(tmp_path):
    """文件暂时不在时打开过的白板，移到回收站又恢复：重启之后还在用，不会过一个月被清掉。"""

    async def main():
        store, board, path = with_a_board(tmp_path)
        hub = Hub(store)
        path.rename(tmp_path / "away")
        await hub.core.load(board)
        (tmp_path / "away").rename(path)
        assert await hub.trash_board(board) and await hub.restore_board(board)
        assert await hub.rename_board(board, "别的") and await hub.rename_board(board, "线性代数")
        store.core.close()
        store = BoardStore(tmp_path)
        hub = Hub(store)
        assert not hub.is_trashed(board) and store.get_meta(board)["name"] == "线性代数"
        assert await hub.purge_expired(time.time() + MONTH) == [] and ids(path) == ["a"]
        store.core.close()

    asyncio.run(main())


@pytest.mark.parametrize("how", ["expired", "emptied", "one"])
def test_a_board_restored_on_another_computer_survives_the_trash_here(tmp_path, how):
    async def main():
        store, board, path = with_a_board(tmp_path)
        hub = Hub(store)
        assert await hub.trash_board(board)
        change(path, "from-other-mac", trashed=None)
        if how == "expired":
            assert await hub.purge_expired(time.time() + MONTH) == []
        elif how == "emptied":
            assert await hub.empty_trash() == 0
        else:  # 界面上还显示它在回收站里，点了彻底删除：删掉登记的那份，别处改的留下
            assert await hub.purge_board(board)
        kept = [meta for meta in store.list_metas() if "线性代数" in meta["name"]]
        assert len(kept) == 1 and "trashed" not in kept[0]["data"]
        assert ids(store.core.board_path(kept[0]["id"])) == ["a", "from-other-mac"]
        assert (kept[0]["id"] == board) == (how != "one")
        store.core.close()

    asyncio.run(main())


def test_a_board_nobody_else_touched_is_deleted_when_its_time_is_up(tmp_path):
    async def main():
        store, board, path = with_a_board(tmp_path)
        hub = Hub(store)
        await hub.trash_board(board)
        assert await hub.purge_expired(time.time() + MONTH) == [board]
        assert not path.exists() and len(store.list_metas()) == 1
        store.core.close()

    asyncio.run(main())


# ------------------------------------------------------------ 启动时读不到


def test_a_page_that_creates_its_board_does_not_replace_a_missing_one(tmp_path):
    """应用的页面每次打开都带着「没有就新建」：文件只是暂时不在时，不能新建一块空的顶替。"""

    async def main():
        async with running(tmp_path) as client:
            ws = await client.ws_connect("/ws")
            hello = {"t": "hello", "v": 2, "client": "p1", "board": "lesson-1", "create": {"name": "第一课"}}
            await ws.send_json(hello)
            assert (await ws.receive_json(timeout=5))["board"]["id"] == "lesson-1"
            await ws.send_json({"t": "op", "board": "lesson-1", "cid": "c1", "op": {"op": "add", "strokes": [LINE]}})
            await ws.close()
        path = tmp_path / "data" / "boards" / "lesson-1.wbz"
        path.rename(tmp_path / "away")
        async with running(tmp_path) as client:
            ws = await client.ws_connect("/ws")
            await ws.send_json(hello)
            shown = await ws.receive_json(timeout=5)
            assert shown["locked"]["reason"] == "missing"
            await ws.close()
        assert not path.exists()
        (tmp_path / "away").rename(path)
        async with running(tmp_path) as client:
            ws = await client.ws_connect("/ws")
            await ws.send_json(hello)
            shown = await ws.receive_json(timeout=5)
            assert shown["locked"] is None and [s["id"] for s in shown["strokes"]] == ["a"]
            await ws.close()

    asyncio.run(main())


def test_the_current_board_missing_at_startup_gives_way_to_another(tmp_path):
    store, board, path = with_a_board(tmp_path)
    store.set_current(board)
    store.core.close()
    path.rename(tmp_path / "away")
    store = BoardStore(tmp_path)
    assert store.current_id != board and board not in [m["id"] for m in store.list_metas()]
    store.core.close()


def test_folders_and_order_survive_a_start_without_space_json(tmp_path, monkeypatch):
    """启动那一刻 ``space.json`` 读不出来（同步盘还没下载）：空文件夹、排序和当前白板不能丢。"""
    store, board, _path = with_a_board(tmp_path)
    store.create_folder("空文件夹")
    other = store.create_board("另一块")["id"]
    store.set_order([board, other])
    store.set_current(board)
    order, folders = store.order(), store.folders()
    store.core.close()
    real = Path.read_text
    with monkeypatch.context() as patch:

        def read_text(self, *args, **kwargs):
            if self.name == "space.json":
                raise OSError(11, "还没下载")
            return real(self, *args, **kwargs)

        patch.setattr(Path, "read_text", read_text)
        store = BoardStore(tmp_path)
        assert store.current_id in (board, other, *order)
        store.create_folder("新的")
    assert (store.folders(), store.order(), store.current_id) == (["新的", *folders], order, board)
    store.core.close()
    store = BoardStore(tmp_path)
    assert (store.folders(), store.order(), store.current_id) == (["新的", *folders], order, board)
    store.core.close()
