"""存储：索引、重建、空间级数据、1.0.x 文件、只读判断。"""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest

from inksync import codec, models, storage
from inksync.storage import BoardFileError, FileStorage


def write_v1(path, meta, strokes=()):
    payload = {"v": 1, "meta": meta, "strokes": [{**s, "p": codec.encode_points_b64(s["p"])} for s in strokes]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zlib.compress(json.dumps(payload).encode()))


def test_empty_storage_has_no_boards(tmp_path):
    store = FileStorage(tmp_path)
    assert store.count() == 0 and store.list() == []
    assert (tmp_path / "index.sqlite").exists()


def test_write_read_and_index(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("b1", {"name": "一"})
    stroke = {"id": "s1", "tool": "pen", "color": "#000000", "w": 3.0, "p": [0.0, 0.0, 0.5, 1.0, 1.0, 0.5], "n": 0}
    mtime = store.write_file(meta, [stroke])
    store.put_meta(meta, mtime)
    store.flush()
    read_meta, strokes, problem = store.read_file("b1")
    assert problem is None and read_meta["name"] == "一" and strokes[0]["p"][0::3] == stroke["p"][0::3]
    assert store.get_meta("b1")["name"] == "一"
    store.close()
    # 重新打开：索引行的修改时间与文件一致，不读文件
    again = FileStorage(tmp_path)
    assert again.get_meta("b1")["name"] == "一"


def test_index_catches_up_with_files_changed_while_closed(tmp_path):
    store = FileStorage(tmp_path)
    for board_id in ("a", "b"):
        meta = models.new_board_meta(board_id, {"name": board_id})
        store.put_meta(meta, store.write_file(meta, []))
    store.close()
    # 进程在索引写入之前退出：文件已经改了名、多了一块、少了一块
    meta = models.new_board_meta("a", {"name": "改过"})
    time.sleep(0.02)
    FileStorage.encode  # noqa: B018
    (tmp_path / "boards" / "a.wbz").write_bytes(FileStorage.encode(meta, []))
    os.utime(tmp_path / "boards" / "a.wbz", (time.time() + 5, time.time() + 5))
    (tmp_path / "boards" / "b.wbz").unlink()
    c = models.new_board_meta("c", {"name": "c"})
    (tmp_path / "boards" / "c.wbz").write_bytes(FileStorage.encode(c, []))
    again = FileStorage(tmp_path)
    assert sorted(again.ids()) == ["a", "c"]
    assert again.get_meta("a")["name"] == "改过"


def test_a_corrupt_index_is_rebuilt(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    store.put_meta(meta, store.write_file(meta, []))
    store.close()
    (tmp_path / "index.sqlite").write_bytes(b"not a database" * 100)
    for suffix in ("-wal", "-shm"):
        (tmp_path / f"index.sqlite{suffix}").unlink(missing_ok=True)
    again = FileStorage(tmp_path)
    assert again.get_meta("a")["name"] == "甲"


def test_kv_survives_index_rebuild(tmp_path):
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["数学", "空的"])
    store.close()
    (tmp_path / "index.sqlite").unlink()
    again = FileStorage(tmp_path)
    assert again.kv.get("folders") == ["数学", "空的"]


def test_list_orders_and_prefix(tmp_path):
    store = FileStorage(tmp_path)
    for index, board_id in enumerate(("u1-a", "u1-b", "u2-a")):
        meta = models.new_board_meta(board_id, {"name": f"n{2 - index}"})
        meta["created"] = meta["updated"] = 1000 + index
        store.put_meta(meta, 0)
    assert [m["id"] for m in store.list()] == ["u2-a", "u1-b", "u1-a"]
    assert [m["id"] for m in store.list(prefix="u1-")] == ["u1-b", "u1-a"]
    assert [m["id"] for m in store.list(order="name")] == ["u2-a", "u1-b", "u1-a"]
    assert [m["id"] for m in store.list(order=["u1-a", "u1-b"])] == ["u2-a", "u1-a", "u1-b"]
    assert [m["id"] for m in store.list(offset=1, limit=1)] == ["u1-b"]
    assert store.count("u1-") == 2


def test_v1_files_are_converted_on_read(tmp_path):
    boards = tmp_path / "boards"
    write_v1(
        boards / "note1.wbz",
        {
            "id": "note1",
            "name": "笔记",
            "kind": "note",
            "background": "lines",
            "folder": "数学",
            "created": 1,
            "updated": 2,
        },
    )
    write_v1(
        boards / "doc1.wbz",
        {
            "id": "doc1",
            "kind": "doc",
            "background": "blank",
            "doc": {"type": "pdf", "name": "a.pdf", "ext": ".pdf", "pages": [[600, 800], [500, 700]]},
        },
    )
    write_v1(
        boards / "q1.wbz",
        {"id": "q1", "kind": "board", "app": "qb", "underlay": {"src": "/apps/qb/q.png", "width": 800}},
        [{"id": "s1", "tool": "pen", "color": "#000000", "w": 3.0, "p": [0.0, 0.0, 0.5], "n": 0}],
    )
    added = []
    store = FileStorage(tmp_path, convert_meta=lambda m: added.append(m["id"]) or m)
    note = store.get_meta("note1")
    assert note["canvas"] == {"mode": "column", "width": 1000.0}
    assert note["background"] == {"pattern": "lines"} and note["data"] == {"folder": "数学"}
    doc = store.get_meta("doc1")
    assert doc["canvas"] == {"mode": "fixed", "width": 600.0, "height": 1524.0}
    assert doc["data"]["doc"]["name"] == "a.pdf"
    meta, strokes, problem = store.read_file("q1")
    assert problem is None and len(strokes) == 1
    assert meta["layers"] == [{"src": "/apps/qb/q.png", "x": 0.0, "y": 0.0, "width": 800.0}]
    assert meta["data"] == {"app": "qb"}
    assert sorted(set(added)) == ["doc1", "note1", "q1"]
    # 写回之后是 v2
    store.write_file(meta, strokes)
    payload = json.loads(zlib.decompress((boards / "q1.wbz").read_bytes()))
    assert payload["v"] == 2 and payload["meta"]["canvas"] == {"mode": "infinite"}


def test_legacy_index_is_offered_until_the_migration_is_finished(tmp_path):
    """迁移做完的标志是 index.json 改了名，不是有了 index.sqlite：它在迁移开始之前就建好了。"""
    legacy = tmp_path / "index.json"
    legacy.write_text(json.dumps({"boards": [{"id": "a"}, {"id": "b"}], "folders": ["空的"], "current": "x"}))
    store = FileStorage(tmp_path)
    assert store.legacy_index["folders"] == ["空的"]
    store.kv.set("order", ["b", "a"])  # 迁移到一半：只搬了这一项，之后进程没了
    store.close()

    again = FileStorage(tmp_path)
    assert [m["id"] for m in again.legacy_index["boards"]] == ["b", "a"]  # 搬过的以 space.json 为准
    assert again.legacy_index["folders"] == ["空的"] and again.legacy_index["current"] == "x"
    again.close()

    legacy.rename(tmp_path / "index.v1.json")
    assert FileStorage(tmp_path).legacy_index is None


def test_unreadable_files_are_listed_and_open_read_only(tmp_path):
    boards = tmp_path / "boards"
    boards.mkdir(parents=True)
    (boards / "bad.wbz").write_bytes(b"garbage")
    newer = {"v": 99, "meta": {"id": "new", "name": "新版", "canvas": {"mode": "infinite"}}, "strokes": []}
    (boards / "new.wbz").write_bytes(zlib.compress(json.dumps(newer).encode()))
    store = FileStorage(tmp_path)
    assert sorted(store.ids()) == ["bad", "new"]
    assert store.read_file("bad")[2]["reason"] == "corrupt"
    assert store.read_file("new")[2] == {"reason": "newer", "version": 99}


def test_rewrite_meta_keeps_strokes(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "旧"})
    stroke = {"id": "s1", "tool": "pen", "color": "#000000", "w": 3.0, "p": [0.0, 0.0, 0.5], "n": 0}
    store.write_file(meta, [stroke])
    store.rewrite_meta({**meta, "name": "新"})
    read_meta, strokes, _ = store.read_file("a")
    assert read_meta["name"] == "新" and [s["id"] for s in strokes] == ["s1"]


def test_the_index_uses_sqlite_rows(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {})
    store.put_meta(meta, 1.0)
    store.flush()
    rows = sqlite3.connect(str(tmp_path / "index.sqlite")).execute("SELECT id, mtime FROM boards").fetchall()
    assert rows == [("a", 1.0)]


# ------------------------------------------------------------ 文件在别处改过


def ink(stroke_id, x=0.0):
    return {"id": stroke_id, "tool": "pen", "color": "#000000", "w": 3.0, "p": [x, 0.0, 0.5, x + 1, 1.0, 0.5], "n": 0}


def save(store, meta, *strokes):
    store.put_meta(meta, store.write_file(meta, list(strokes)))


def on_disk(root):
    """磁盘上的全部内容：{白板名: 笔画 id}。直接解文件，不经过被测的代码。"""
    out = {}
    for path in (root / "boards").glob("*.wbz"):
        payload = json.loads(zlib.decompress(path.read_bytes()))
        out[payload["meta"]["name"]] = [s["id"] for s in payload["strokes"]]
    return out


def change_outside(store, board_id, **meta):
    """别的程序改了文件：多一笔，元数据改几项。"""
    path = store.board_path(board_id)
    payload = json.loads(zlib.decompress(path.read_bytes()))
    payload["strokes"].append({**payload["strokes"][0], "id": "outside"} if payload["strokes"] else {})
    payload["meta"].update(meta)
    path.write_bytes(zlib.compress(json.dumps(payload).encode()))


def test_a_board_changed_outside_is_kept_next_to_ours(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "线性代数"})
    save(store, meta, ink("s1"))
    change_outside(store, "a")
    save(store, meta, ink("s1"), ink("mine"))

    found = on_disk(tmp_path)
    assert found.pop("线性代数") == ["s1", "mine"]
    ((name, strokes),) = found.items()
    assert strokes == ["s1", "outside"]
    assert name.startswith("线性代数 在别处改过的版本 ") and len(name) <= models.MAX_NAME
    # 马上出现在列表里，并且能告诉调用方多了哪一块
    assert sorted(m["name"] for m in store.list()) == sorted(["线性代数", name])
    assert [m["name"] for m in store.take_copies()] == [name] and store.take_copies() == []
    # 之后的保存是在我们自己写的那份上接着写，不再多出一块
    save(store, meta, ink("s1"), ink("mine"), ink("more"))
    assert store.count() == 2
    store.close()
    assert FileStorage(tmp_path).count() == 2


def test_an_outside_version_that_cannot_be_parsed_is_kept_byte_for_byte(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    store.board_path("a").write_bytes(b"half a file")  # 同步盘只写了一半
    save(store, meta, ink("s1"), ink("mine"))
    (copy,) = store.take_copies()
    assert store.board_path(copy["id"]).read_bytes() == b"half a file"
    assert copy["name"].startswith("甲 在别处改过的版本 ")
    assert [s["id"] for s in store.read_file("a")[1]] == ["s1", "mine"]


def test_touching_a_file_does_not_make_a_copy(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    os.utime(store.board_path("a"), (time.time() + 60, time.time() + 60))
    save(store, meta, ink("s1"), ink("s2"))
    assert on_disk(tmp_path) == {"甲": ["s1", "s2"]}


def test_a_file_that_arrives_for_a_new_board_is_not_overwritten(tmp_path):
    """打开目录之后才同步过来的文件，这边不知道有它。"""
    store = FileStorage(tmp_path)
    theirs = models.new_board_meta("q1", {"name": "同步来的"})
    (tmp_path / "boards" / "q1.wbz").write_bytes(FileStorage.encode(theirs, [ink("theirs")]))
    save(store, models.new_board_meta("q1", {"name": "新的"}))
    found = on_disk(tmp_path)
    assert found.pop("新的") == [] and list(found.values()) == [["theirs"]]


def test_a_version_from_a_newer_release_is_kept_whole(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    path = store.board_path("a")
    payload = json.loads(zlib.decompress(path.read_bytes()))
    payload.update(v=99, future={"x": 1})
    payload["meta"]["future"] = "y"
    path.write_bytes(zlib.compress(json.dumps(payload).encode()))
    save(store, meta, ink("mine"))
    (copy,) = store.take_copies()
    kept = json.loads(zlib.decompress(store.board_path(copy["id"]).read_bytes()))
    assert kept["v"] == 99 and kept["future"] == {"x": 1} and kept["meta"]["future"] == "y"


def test_convert_copy_completes_the_outside_version(tmp_path):
    seen = []

    def convert(source_id, meta):
        seen.append((source_id, meta["id"]))
        return {**meta, "data": {**meta["data"], "from": source_id}}

    store = FileStorage(tmp_path, convert_copy=convert)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    change_outside(store, "a")
    save(store, meta, ink("s1"))
    (copy,) = store.take_copies()
    assert seen == [("a", copy["id"])] and copy["data"] == {"from": "a"}
    assert store.read_file(copy["id"])[0]["data"] == {"from": "a"}


def test_renaming_keeps_what_changed_outside(tmp_path):
    """没打开的白板在别处改过：改名只改名字，不把索引里旧的那份元数据写回去。"""
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "旧", "data": {"folder": "数学", "page": 1}})
    save(store, meta, ink("s1"))
    change_outside(
        store, "a", canvas={"mode": "fixed", "width": 600, "height": 800}, data={"folder": "数学", "page": 2}
    )
    known = store.get_meta("a")
    wanted = {**known, "name": "新", "data": {**known["data"], "star": True}}
    store.put_meta(wanted, store.rewrite_meta(wanted))
    meta, strokes, problem = store.read_file("a")
    assert problem is None and [s["id"] for s in strokes] == ["s1", "outside"]
    assert meta["name"] == "新" and meta["canvas"]["mode"] == "fixed"
    assert meta["data"] == {"folder": "数学", "page": 2, "star": True}
    assert store.get_meta("a") == meta and store.count() == 1


def test_opening_a_board_changed_outside_updates_the_list(tmp_path):
    store = FileStorage(tmp_path)
    save(store, models.new_board_meta("a", {"name": "旧"}), ink("s1"))
    change_outside(store, "a", name="别处改的名字")
    assert store.read_file("a")[0]["name"] == "别处改的名字"
    assert store.get_meta("a")["name"] == "别处改的名字"


def test_nothing_is_written_when_the_outside_version_cannot_be_kept(tmp_path, monkeypatch):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    change_outside(store, "a")
    before = store.board_path("a").read_bytes()

    def full(*_args):
        raise OSError(28, "磁盘满")

    monkeypatch.setattr(storage, "atomic_write", full)
    with pytest.raises(OSError):
        store.write_file(meta, [ink("mine")])
    assert store.board_path("a").read_bytes() == before
    monkeypatch.undo()
    save(store, meta, ink("mine"))  # 有空间之后再存，两份都在
    assert sorted(on_disk(tmp_path).values()) == [["mine"], ["s1", "outside"]]


# ------------------------------------------------------------ 暂时不在、暂时读不出


def test_a_board_whose_file_is_away_is_locked(tmp_path):
    store = FileStorage(tmp_path)
    save(store, models.new_board_meta("a", {"name": "甲", "canvas": {"mode": "column", "width": 1000}}), ink("s1"))
    path = store.board_path("a")
    path.rename(tmp_path / "aside")
    meta, strokes, problem = store.read_file("a")
    assert problem["reason"] == "missing" and strokes == []
    assert meta["name"] == "甲" and meta["canvas"]["mode"] == "column"
    (tmp_path / "aside").rename(path)
    assert store.read_file("a")[2] is None  # 回来之后照常


def test_a_board_that_was_never_written_opens_empty(tmp_path):
    store = FileStorage(tmp_path)
    store.put_meta(models.new_board_meta("a", {"name": "甲"}))
    assert store.read_file("a")[2] is None
    assert store.read_file("nobody")[2] is None


def test_a_file_that_came_back_is_not_overwritten_after_unlocking(tmp_path):
    """文件不在时选了「仍然编辑」，写之前文件又回来了。"""
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta, ink("s1"))
    path = store.board_path("a")
    path.rename(tmp_path / "aside")
    store.read_file("a")
    assert store.backup_file("a") is None
    (tmp_path / "aside").rename(path)
    save(store, meta, ink("mine"))
    found = on_disk(tmp_path)
    assert found.pop("甲") == ["mine"] and list(found.values()) == [["s1"]]


def test_a_backed_up_board_is_overwritten_without_another_copy(tmp_path):
    store = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    save(store, meta)
    store.board_path("a").write_bytes(b"garbage")
    assert store.read_file("a")[2]["reason"] == "corrupt"
    assert store.backup_file("a").read_bytes() == b"garbage"
    save(store, meta, ink("s1"))
    assert on_disk(tmp_path) == {"甲": ["s1"]}


@pytest.fixture
def unreadable(monkeypatch):
    """``unreadable(True)`` 期间白板文件一概读不出来（外置盘抽风、权限没给）。"""
    real, broken = Path.read_bytes, []

    def read_bytes(self):
        if broken and self.suffix == ".wbz":
            raise PermissionError(13, "暂时读不出", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return lambda on: broken.append(1) if on else broken.clear()


def lecture():
    return models.new_board_meta(
        "a", {"name": "讲义", "canvas": {"mode": "fixed", "width": 600, "height": 800}, "data": {"folder": "数学"}}
    )


def test_a_file_unreadable_at_startup_keeps_its_metadata(tmp_path, unreadable, monkeypatch):
    store = FileStorage(tmp_path)
    save(store, lecture(), ink("s1"))
    store.close()
    (tmp_path / "index.sqlite").unlink()
    unreadable(True)
    store = FileStorage(tmp_path)
    assert store.ids() == ["a"]
    unreadable(False)

    # 这时改名：只有名字进了文件
    renamed = {**store.get_meta("a"), "name": "改名"}
    store.put_meta(renamed, store.rewrite_meta(renamed))
    for meta in (store.get_meta("a"), store.read_file("a")[0], FileStorage(tmp_path).get_meta("a")):
        assert (meta["name"], meta["canvas"]["mode"], meta["data"]) == ("改名", "fixed", {"folder": "数学"})


def test_a_file_unreadable_at_startup_is_read_again_later(tmp_path, unreadable, monkeypatch):
    monkeypatch.setattr(storage, "RETRY_UNREAD", 0.0)
    store = FileStorage(tmp_path)
    save(store, lecture(), ink("s1"))
    store.close()
    (tmp_path / "index.sqlite").unlink()
    unreadable(True)
    store = FileStorage(tmp_path)
    assert store.list()[0]["name"] == ""
    store.flush()
    unreadable(False)
    store.list()
    store.flush()  # 重读在索引线程里，等它做完
    assert store.list()[0]["name"] == "讲义"


def test_a_locked_board_renamed_after_the_file_became_readable_keeps_the_rest(tmp_path, unreadable):
    store = FileStorage(tmp_path)
    save(store, lecture(), ink("s1"))
    store.close()
    (tmp_path / "index.sqlite").unlink()
    unreadable(True)
    store = FileStorage(tmp_path)
    opened, _, problem = store.read_file("a")
    assert problem["reason"] == "unreadable"
    unreadable(False)
    for name in ("第一次", "第二次"):  # 打开的那份一直是没读出来时的
        opened = {**opened, "name": name}
        store.put_meta(opened, store.rewrite_meta(opened))
        meta = store.read_file("a")[0] if name == "第二次" else store.get_meta("a")
        assert (meta["name"], meta["canvas"]["mode"], meta["data"]) == (name, "fixed", {"folder": "数学"})


def test_blank_rows_left_by_earlier_versions_are_read_again(tmp_path):
    """1.3.0 及以前：启动时读不出来就把空元数据连同修改时间写进索引，以后再也不重读。"""
    store = FileStorage(tmp_path)
    save(store, lecture(), ink("s1"))
    store.close()
    blank = models.sanitize_meta({"id": "a", "updated": 0})
    with sqlite3.connect(str(tmp_path / "index.sqlite")) as db:
        db.execute("UPDATE boards SET meta = ?", (json.dumps(blank),))
    db.close()
    assert FileStorage(tmp_path).get_meta("a")["name"] == "讲义"


def test_metadata_that_never_reached_the_file_does_not_outlive_the_process(tmp_path):
    """索引先记下、文件还没写就退出：以文件为准，不能拿索引里的画布配文件里的笔画。"""
    store = FileStorage(tmp_path)
    save(store, lecture(), ink("s1"))
    store.put_meta({**lecture(), "canvas": {"mode": "fixed", "width": 600, "height": 1600}})
    assert store.get_meta("a")["canvas"]["height"] == 1600
    store.close()
    assert FileStorage(tmp_path).get_meta("a")["canvas"]["height"] == 800


def test_space_data_that_cannot_be_read_is_not_overwritten(tmp_path):
    (tmp_path / "space.json").write_text('{"folders": ["数学"')
    store = FileStorage(tmp_path)
    assert store.kv.get("folders") is None
    store.kv.set("current", "a")
    (aside,) = tmp_path.glob("space.unreadable-*.json")
    assert aside.read_text() == '{"folders": ["数学"'


def test_space_data_changed_outside_keeps_both_changes(tmp_path):
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["数学"])
    (tmp_path / "space.json").write_text(json.dumps({"folders": ["数学", "物理"]}))
    store.kv.set("current", "a")
    assert json.loads((tmp_path / "space.json").read_text()) == {"folders": ["数学", "物理"], "current": "a"}


def test_an_index_that_cannot_be_opened_is_left_alone(tmp_path):
    """目录只读、磁盘满时索引打不开，但它没有坏：不能删掉，白板也要照常打开。"""
    (tmp_path / "boards").mkdir()
    (tmp_path / "boards" / "a.wbz").write_bytes(FileStorage.encode(lecture(), [ink("s1")]))
    (tmp_path / "index.sqlite").mkdir()  # sqlite 报 unable to open database file，和只读时一样
    store = FileStorage(tmp_path)
    assert store.get_meta("a")["name"] == "讲义" and len(store.read_file("a")[1]) == 1
    save(store, {**lecture(), "name": "改过"}, ink("s1"), ink("s2"))
    store.close()
    assert (tmp_path / "index.sqlite").is_dir()


# ------------------------------------------------------------ 写到一半被杀

CHILD = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from inksync import models, storage
from inksync.storage import FileStorage

root, step, count = sys.argv[2], sys.argv[3], int(sys.argv[4])
store = FileStorage(root)

def stroke(i, version):
    return {"id": f"{version}-{i}", "tool": "pen", "color": "#000000", "w": 3.0,
            "p": [j * 1.7 % 977 + i for j in range(300)], "n": i}

meta = store.get_meta("a") or models.new_board_meta("a", {"name": "甲"})
def write(version):
    store.put_meta(dict(meta, data={"version": version}), store.write_file(
        dict(meta, data={"version": version}), [stroke(i, version) for i in range(count)]))

if step == "loop":
    print("ready", flush=True)
    version = 0
    while True:
        version += 1
        write(version)

real = getattr(os, step.split(":")[1])
def dying(*args, **kwargs):
    if step.startswith("before"):
        os.kill(os.getpid(), signal.SIGKILL)
    real(*args, **kwargs)
    os.kill(os.getpid(), signal.SIGKILL)
setattr(storage.os, step.split(":")[1], dying)
write("new")
"""


def child(root, step, count=40, **kwargs):
    package = str(Path(storage.__file__).resolve().parents[1])
    return subprocess.Popen([sys.executable, "-c", CHILD, package, str(root), step, str(count)], **kwargs)


def test_killed_while_saving_leaves_a_whole_version(tmp_path):
    """真的杀进程：保存一块大白板的过程中随便什么时候被杀，磁盘上都是完整的某一版。"""
    for round_ in range(8):
        process = child(tmp_path, "loop", 200, stdout=subprocess.PIPE)
        assert process.stdout.readline() == b"ready\n"
        time.sleep(0.05 + round_ * 0.023)  # 落在写入的不同阶段；结果和落在哪里无关
        process.send_signal(signal.SIGKILL)
        process.wait()
        process.stdout.close()
        store = FileStorage(tmp_path, lock_wait=0)  # 被杀的进程没有留下锁
        for board_id in store.ids():
            meta, strokes, problem = store.read_file(board_id)
            assert problem is None and len(strokes) == 200
            assert {s["id"].split("-")[0] for s in strokes} == {str(meta["data"]["version"])}
        assert len(store.ids()) <= 1
        store.close()
    assert store.ids() == ["a"]


@pytest.mark.parametrize("step", ["before:fsync", "after:fsync", "before:replace", "after:replace"])
def test_killed_at_each_step_of_a_save(tmp_path, step):
    store = FileStorage(tmp_path)
    save(store, models.new_board_meta("a", {"name": "甲"}), ink("old"))
    store.close()
    process = child(tmp_path, step)
    assert process.wait(30) == -signal.SIGKILL
    again = FileStorage(tmp_path, lock_wait=0)
    _, strokes, problem = again.read_file("a")
    assert problem is None
    assert len(strokes) == (40 if step == "after:replace" else 1)
    assert again.ids() == ["a"]


def test_a_file_that_cannot_be_imported_is_reported_without_its_path(tmp_path, caplog):
    store = FileStorage(tmp_path / "data")
    missing = tmp_path / "不在了.wbz"
    with pytest.raises(BoardFileError) as caught:
        store.copy_in(missing, "b1")
    assert str(caught.value).startswith("文件打不开") and str(tmp_path) not in str(caught.value)
    assert str(missing) in caplog.text
    store.close()
