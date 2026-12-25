"""白板文件在别处被动过、暂时不在、读到一半又变了：内容都要在，状态不能退回旧的。"""

from __future__ import annotations

import errno
import json
import os
import shutil
import threading
import zlib
from pathlib import Path

import pytest

from inksync import codec, models, storage
from inksync.storage import FileStorage


def ink(stroke_id, n=0, **extra):
    points = [0.0, 0.0, 0.5, 5.0, 5.0, 0.5]
    return {"id": stroke_id, "tool": "pen", "color": "#111111", "w": 3.0, "n": n, "p": points, **extra}


def words(stroke_id, text, n=0):
    box = [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]
    return {"id": stroke_id, "tool": "text", "color": "#111111", "w": 1.0, "n": n, "p": box, "x": text, "fs": 20.0}


def put(store, meta, *strokes):
    store.put_meta(meta, store.write_file(meta, list(strokes)))


def read(path):
    return json.loads(zlib.decompress(path.read_bytes()))


def replace(path, payload):
    """像同步盘那样换掉文件：先写好再替换。"""
    aside = path.with_name(path.name + ".sync")
    aside.write_bytes(zlib.compress(json.dumps(payload).encode()))
    os.replace(aside, path)


def raw(stroke):
    return {**stroke, "p": codec.encode_points_b64(stroke["p"])}


def outside(path, *strokes, **meta):
    """别处的程序把整块白板换成这些笔画。"""
    payload = read(path)
    payload["strokes"] = [raw(stroke) for stroke in strokes]
    payload["meta"].update(meta)
    replace(path, payload)


def on_disk(root):
    """每块白板里有哪几笔，按 id。"""
    return {path.stem: sorted(s["id"] for s in read(path)["strokes"]) for path in (root / "boards").glob("*.wbz")}


@pytest.fixture
def store(tmp_path):
    opened = FileStorage(tmp_path)
    put(opened, models.new_board_meta("a", {"name": "甲"}), ink("s1"))
    yield opened
    opened.close()


# ------------------------------------------------------------ 暂时读不到


def test_a_change_made_while_locked_can_be_taken_back(store, tmp_path):
    """文件不在时打开，回来之后改名再改回：文件里也要改回来，不能停在中间那个名字。"""
    path = store.board_path("a")
    path.rename(tmp_path / "aside")
    held, _strokes, problem = store.read_file("a")
    assert problem["reason"] == "missing"
    (tmp_path / "aside").rename(path)
    for name in ("乙", "甲", "丙"):
        held = {**held, "name": name, "data": {"trashed": 1.0} if name == "乙" else {}}
        store.put_meta(held, store.rewrite_meta(held))
        assert (read(path)["meta"]["name"], store.get_meta("a")["name"]) == (name, name)
        assert ("trashed" in read(path)["meta"]["data"]) == (name == "乙")
    assert on_disk(tmp_path) == {"a": ["s1"]}


@pytest.mark.parametrize("reason", ["missing", "unreadable"])
def test_a_board_whose_content_was_never_read_cannot_be_unlocked(store, tmp_path, monkeypatch, reason):
    """解锁之后屏幕上是空的，一写就成了只有新笔画的板：没读到内容就不许解锁，文件回来以后也不许。"""
    path = store.board_path("a")
    if reason == "missing":
        path.rename(tmp_path / "aside")
        assert store.read_file("a")[2]["reason"] == reason
        with pytest.raises(OSError):
            store.backup_file("a")
        (tmp_path / "aside").rename(path)
    else:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError(13, "读不出")))
            assert store.read_file("a")[2]["reason"] == reason
    with pytest.raises(OSError):
        store.backup_file("a")
    assert not list((tmp_path / "backups").rglob("*.wbz"))
    # 重新读到之后照常
    assert store.read_file("a")[2] is None and store.backup_file("a").exists()


# ------------------------------------------------------------ 启动时文件不在


def gone_at_start(tmp_path):
    store = FileStorage(tmp_path)
    put(store, models.new_board_meta("a", {"name": "甲", "data": {"folder": "数学"}}), ink("s1"))
    store.close()
    store.board_path("a").rename(tmp_path / "aside")
    return FileStorage(tmp_path)


def test_a_board_that_is_gone_at_startup_is_not_mistaken_for_a_new_one(tmp_path):
    """列表里不显示它（可能真的删了），但记得有过：同一个 id 不能当成没有的再建一块。"""
    store = gone_at_start(tmp_path)
    for _ in range(2):  # 再重启一次也还记得
        assert store.list() == [] and store.ids() == [] and store.count() == 0
        assert store.get_meta("a") is None and store.exists("a")
        meta, strokes, problem = store.read_file("a")
        assert problem["reason"] == "missing" and strokes == [] and meta["name"] == "甲"
        # 只读的时候改名也不算它回来了
        store.put_meta({**meta, "name": "甲"}, store.rewrite_meta(meta))
        assert store.list() == [] and store.read_file("a")[2]["reason"] == "missing"
        store.close()
        store = FileStorage(tmp_path)
    store.close()


def test_a_board_that_comes_back_is_listed_without_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "RETRY_UNREAD", 0.0)
    store = gone_at_start(tmp_path)
    (tmp_path / "aside").rename(store.board_path("a"))
    store.list()
    store.flush()
    assert [(m["id"], m["name"], m["data"]) for m in store.list()] == [("a", "甲", {"folder": "数学"})]
    assert store.read_file("a")[2] is None
    store.close()
    again = FileStorage(tmp_path)
    assert again.ids() == ["a"]
    again.close()


def test_a_board_that_comes_back_is_read_when_it_is_opened(tmp_path):
    store = gone_at_start(tmp_path)
    (tmp_path / "aside").rename(store.board_path("a"))
    assert len(store.read_file("a")[1]) == 1
    assert store.ids() == ["a"]
    store.close()


def test_a_board_that_is_gone_can_be_deleted_and_is_forgotten_after_a_while(tmp_path, monkeypatch):
    store = gone_at_start(tmp_path)
    assert store.drop("a") and not store.drop("a") and not store.exists("a")
    store.close()
    store = FileStorage(tmp_path)
    assert not store.exists("a")
    # 真的在访达里删掉的：过了期限，这个 id 又可以新建
    put(store, models.new_board_meta("b", {"name": "乙"}))
    store.close()
    store.board_path("b").unlink()
    FileStorage(tmp_path).close()
    monkeypatch.setattr(storage, "REMEMBER_GONE", -1.0)
    store = FileStorage(tmp_path)
    assert not store.exists("b") and store.read_file("b")[2] is None
    store.close()


# ------------------------------------------------------------ 删除


def test_deleting_a_board_that_was_changed_outside_keeps_the_change(store, tmp_path):
    outside(store.board_path("a"), ink("s1"), ink("theirs", 1))
    store.drop("a")
    store.delete_file("a")
    ((kept, strokes),) = on_disk(tmp_path).items()
    assert kept != "a" and strokes == ["s1", "theirs"]
    assert store.get_meta(kept)["name"].startswith("甲 在别处改过的版本") and not store.exists("a")
    # 另存的那份没有再变：删掉就是删掉
    store.drop(kept)
    store.delete_file(kept)
    assert on_disk(tmp_path) == {}


def test_deleting_a_board_that_only_has_a_new_date_leaves_nothing(store, tmp_path):
    os.utime(store.board_path("a"), (1, 1))
    store.drop("a")
    store.delete_file("a")
    assert on_disk(tmp_path) == {}
    # 刚启动、还没打开过，不知道内容是哪一份的，按元数据认
    put(store, models.new_board_meta("b", {"name": "乙"}), ink("s1"))
    store.close()
    again = FileStorage(tmp_path)
    os.utime(again.board_path("b"), (1, 1))
    again.drop("b")
    again.delete_file("b")
    assert on_disk(tmp_path) == {}
    again.close()


@pytest.mark.parametrize("opened", [True, False])
def test_deleting_a_board_that_cannot_be_read_moves_the_file_aside(store, tmp_path, opened):
    """读不出来就不知道删的是什么：文件挪到 backups/ 里，不再出现在白板库里。"""
    path = store.board_path("a")
    path.write_bytes(b"garbage")
    if opened:
        assert store.read_file("a")[2]["reason"] == "corrupt"
        store.backup_file("a")
        path.write_bytes(b"other garbage")
    store.drop("a")
    store.delete_file("a")
    assert not path.exists() and store.list() == []
    kept = [item.read_bytes() for item in (tmp_path / "backups").rglob("*.wbz")]
    assert (b"other garbage" if opened else b"garbage") in kept


def test_refresh_follows_the_file(store):
    assert not store.refresh("a") and not store.refresh("nobody")
    outside(store.board_path("a"), ink("s1"), name="别处改的名字")
    assert store.refresh("a") and store.get_meta("a")["name"] == "别处改的名字"
    assert not store.refresh("a")


def test_refresh_does_not_take_the_boards_own_save_for_a_change_elsewhere(store):
    """上一次保存刚换好文件、还没登记，这时又改了一项：文件里的是旧的，不能拿它盖掉刚改的。"""
    first = dict(store.get_meta("a"), name="先改的")
    store.write_file(first, [ink("s1")])
    store.put_meta(dict(first, name="后改的"))
    assert not store.refresh("a") and store.get_meta("a")["name"] == "后改的"
    outside(store.board_path("a"), ink("s1"), name="别处改的名字")
    assert store.refresh("a") and store.get_meta("a")["name"] == "别处改的名字"


# ------------------------------------------------------------ 读的时候变了


def test_a_board_renamed_while_it_is_being_read_keeps_the_new_name(store, tmp_path, monkeypatch):
    decode, renamed = store._decode, []

    def slow(board_id, payload):
        if not renamed:
            renamed.append(True)
            meta = {**store.get_meta("a"), "name": "新名"}
            store.put_meta(meta, store.rewrite_meta(meta))
        return decode(board_id, payload)

    monkeypatch.setattr(store, "_decode", slow)
    meta, strokes, problem = store.read_file("a")
    assert problem is None and meta["name"] == "新名" and len(strokes) == 1
    assert store.get_meta("a")["name"] == "新名"
    put(store, meta, ink("s1"), ink("s2", 1))
    assert on_disk(tmp_path) == {"a": ["s1", "s2"]}


def test_a_file_that_keeps_changing_while_it_is_read_is_still_kept(store, tmp_path, monkeypatch):
    decode, count = store._decode, []

    def slow(board_id, payload):
        count.append(1)
        outside(store.board_path("a"), *[ink(f"x{i}", i) for i in range(len(count))])
        return decode(board_id, payload)

    monkeypatch.setattr(store, "_decode", slow)
    meta, strokes, problem = store.read_file("a")
    assert problem is None and len(count) < 10
    last = [f"x{i}" for i in range(len(count))]
    monkeypatch.undo()
    put(store, meta, *strokes, ink("mine", 50))
    found = on_disk(tmp_path)
    assert "mine" in found.pop("a") and list(found.values()) == [last]


# ------------------------------------------------------------ 另存的份数


def copies(root):
    return {board: strokes for board, strokes in on_disk(root).items() if board != "a"}


def test_two_programs_writing_the_same_board_do_not_flood_the_library(tmp_path):
    one = FileStorage(tmp_path)
    meta = models.new_board_meta("a", {"name": "甲"})
    put(one, meta, ink("s1"))
    two = FileStorage(tmp_path)
    one.read_file("a")
    two.read_file("a")
    for i in range(20):
        side, who = (one, "one") if i % 2 else (two, "two")
        side.write_file(meta, [ink("s1"), *[ink(f"{who}{k}", k + 1) for k in range(i + 1)]])
    assert len(on_disk(tmp_path)) == 3  # 正在用的那份，加上每边替对方留的一份
    everything = {stroke for strokes in on_disk(tmp_path).values() for stroke in strokes}
    assert everything == {"s1", *[f"one{k}" for k in range(20)], *[f"two{k}" for k in range(19)]}
    one.close()
    two.close()


def test_what_the_other_side_erased_later_is_still_in_the_copy(store, tmp_path):
    path = store.board_path("a")
    outside(path, ink("s1"), ink("x1", 1))
    put(store, store.get_meta("a"), ink("mine"))
    outside(path, ink("x2", 2))
    put(store, store.get_meta("a"), ink("mine"))
    assert list(copies(tmp_path).values()) == [["s1", "x1", "x2"]]
    assert len(store.take_copies()) == 1


def test_the_same_outside_version_is_kept_once(store, tmp_path):
    path = store.board_path("a")
    outside(path, ink("x1"))
    theirs = path.read_bytes()
    for i in range(3):
        put(store, store.get_meta("a"), ink("mine"), ink(f"m{i}", 1))
        path.write_bytes(theirs)
    put(store, store.get_meta("a"), ink("mine"))
    assert list(copies(tmp_path).values()) == [["x1"]]
    # 那一份删掉之后又出现：重新留一份
    (kept,) = copies(tmp_path)
    store.drop(kept)
    store.delete_file(kept)
    path.write_bytes(theirs)
    put(store, store.get_meta("a"), ink("mine"))
    assert list(copies(tmp_path).values()) == [["x1"]]


@pytest.mark.parametrize("what", ["opened", "renamed", "later", "other name", "text"])
def test_a_copy_is_not_added_to_when_that_could_lose_something(store, tmp_path, monkeypatch, what):
    path = store.board_path("a")
    outside(path, words("t", "买牛奶和鸡蛋"))
    put(store, store.get_meta("a"), ink("mine"))
    (first,) = store.take_copies()
    if what == "opened":
        store.read_file(first["id"])
    elif what == "renamed":
        renamed = {**store.get_meta(first["id"]), "name": "留着"}
        store.put_meta(renamed, store.rewrite_meta(renamed))
    elif what == "later":
        monkeypatch.setattr(storage, "MERGE_COPIES", 0.0)
    new = {"text": [words("t", "买苹果")], "other name": [words("t", "买牛奶和鸡蛋")]}.get(what)
    outside(
        path, *(new or [words("t", "买牛奶和鸡蛋"), ink("x2", 1)]), **({"name": "丙"} if what == "other name" else {})
    )
    before = store.board_path(first["id"]).read_bytes()
    put(store, store.get_meta("a"), ink("mine"))
    assert len(copies(tmp_path)) == 2 and store.board_path(first["id"]).read_bytes() == before


def test_a_change_that_arrives_while_the_last_one_is_being_kept(store, tmp_path, monkeypatch):
    """另存要读、要写，这会儿文件又被换掉：后来的那份也要留下。"""
    path, make_copy = store.board_path("a"), store._make_copy

    def slow(*args):
        made = make_copy(*args)
        outside(path, ink("x1"), ink("x2", 1))
        return made

    monkeypatch.setattr(store, "_make_copy", slow)
    outside(path, ink("x1"))
    put(store, store.get_meta("a"), ink("mine"))
    assert on_disk(tmp_path)["a"] == ["mine"] and list(copies(tmp_path).values()) == [["x1", "x2"]]


def test_a_file_that_never_stops_changing_is_left_for_the_next_save(store, monkeypatch):
    path, count, save_outside = store.board_path("a"), [], store._save_outside

    def busy(*args):
        known = save_outside(*args)
        count.append(1)
        outside(path, ink(f"x{len(count)}"))
        return known

    monkeypatch.setattr(store, "_save_outside", busy)
    outside(path, ink("x0"))
    with pytest.raises(OSError):
        store.write_file(store.get_meta("a"), [ink("mine")])
    assert len(count) < 10 and [s["id"] for s in read(path)["strokes"]] == [f"x{len(count)}"]


def test_text_that_only_grew_goes_into_the_same_copy(store, tmp_path):
    path = store.board_path("a")
    for text in ("买", "买奶", "买牛奶", "买牛奶和蛋"):
        outside(path, words("t", text))
        put(store, store.get_meta("a"), ink("mine"))
    (kept,) = copies(tmp_path)
    assert [s["x"] for s in store.read_file(kept)[1]] == ["买牛奶和蛋"]


# ------------------------------------------------------------ 磁盘满


@pytest.mark.parametrize("step", ["keep", "backup"])
def test_a_copy_cut_short_by_a_full_disk_is_removed(store, tmp_path, monkeypatch, step):
    """不支持硬链接的盘上只能整份复制：写到一半磁盘满，不留下半份。"""
    path = store.board_path("a")
    path.write_bytes(b"garbage" * 100)
    if step == "backup":
        store.read_file("a")

    def refuse(*_args, **_kwargs):
        raise OSError(errno.ENOTSUP, "不支持硬链接")

    def full(source, target, **_kwargs):
        Path(target).write_bytes(Path(source).read_bytes()[:100])
        raise OSError(errno.ENOSPC, "磁盘满")

    monkeypatch.setattr(os, "link", refuse)
    monkeypatch.setattr(shutil, "copy2", full)
    monkeypatch.setattr(shutil, "copyfile", full)
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    for _ in range(3):
        with pytest.raises(OSError):
            store.backup_file("a") if step == "backup" else store.write_file(store.get_meta("a"), [ink("mine")])
    assert {p for p in tmp_path.rglob("*") if p.is_file()} == before


# ------------------------------------------------------------ space.json


@pytest.fixture
def unreadable_space(monkeypatch):
    real, broken = Path.read_text, []

    def read_text(self, *args, **kwargs):
        if broken and self.name == "space.json":
            raise OSError(errno.EDEADLK, "还没下载", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    return lambda on: broken.append(1) if on else broken.clear()


def test_space_data_unreadable_for_a_while_is_put_back_together(tmp_path, unreadable_space):
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["数学", "空的"])
    store.kv.set("order", ["a", "b"])
    store.kv.set("current", "a")
    store.close()
    before = (tmp_path / "space.json").read_bytes()
    unreadable_space(True)
    store = FileStorage(tmp_path)
    store.kv.set("current", "b", guess=True)  # 程序自己猜的：读出来以后以文件为准
    store.kv.set("folders", ["数学"], guess=True)
    store.kv.set("folders", ["数学", "物理"])  # 用户新建的文件夹
    store.kv.set("order", ["c"])
    assert (store.kv.get("current"), store.kv.get("folders"), store.kv.get("order")) == ("b", ["数学", "物理"], ["c"])
    assert (tmp_path / "space.json").read_bytes() == before
    assert not store.kv.readable and not list(tmp_path.glob("space.unreadable*"))
    unreadable_space(False)
    assert store.kv.get("folders") == ["数学", "空的", "物理"]
    assert store.kv.get("order") == ["c", "a", "b"] and store.kv.get("current") == "a" and store.kv.readable
    store.close()
    again = FileStorage(tmp_path)
    assert again.kv.get("folders") == ["数学", "空的", "物理"] and again.kv.get("order") == ["c", "a", "b"]
    again.close()


def test_space_data_that_becomes_unreadable_keeps_what_was_set(tmp_path, unreadable_space, caplog):
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["数学"])
    (tmp_path / "space.json").write_text(json.dumps({"folders": ["数学", "物理"]}))
    unreadable_space(True)
    store.kv.set("folders", [])
    assert store.kv.get("folders") == []
    unreadable_space(False)
    store.close()  # 关掉之前再试一次
    assert json.loads((tmp_path / "space.json").read_text()) == {"folders": ["物理"]}
    # 一直读不出来：不动文件，日志里说没存上哪几项
    store = FileStorage(tmp_path)
    (tmp_path / "space.json").write_text(json.dumps({"folders": ["化学"]}))
    unreadable_space(True)
    store.kv.set("current", "a")
    store.close()
    unreadable_space(False)
    assert json.loads((tmp_path / "space.json").read_text()) == {"folders": ["化学"]} and "current" in caplog.text


def test_space_data_that_turns_out_to_be_damaged_is_kept_aside(tmp_path, unreadable_space):
    """先是读不出来，后来读到的是下载了一半的：坏的那份改名留下，不能直接盖掉。"""
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["数学"])
    store.close()
    path = tmp_path / "space.json"
    half = path.read_bytes()[:-3]
    unreadable_space(True)
    store = FileStorage(tmp_path)
    store.kv.set("folders", ["物理"])
    path.write_bytes(half)
    unreadable_space(False)
    assert store.kv.get("folders") == ["物理"] and json.loads(path.read_text()) == {"folders": ["物理"]}
    assert [aside.read_bytes() for aside in tmp_path.glob("space.unreadable-*.json")] == [half]
    store.close()


@pytest.mark.parametrize("opened", [True, False])
def test_a_change_never_written_to_the_file_is_not_taken_for_someone_elses(tmp_path, opened):
    """文件不在的时候改了元数据，文件原样回来：删掉时和文件里原来那份比，不多留一块。"""
    store = FileStorage(tmp_path)
    put(store, models.new_board_meta("a", {"name": "甲"}), ink("s1"))
    store.close()
    store = FileStorage(tmp_path)
    path = store.board_path("a")
    content = path.read_bytes()
    path.unlink()
    if opened:
        assert store.read_file("a")[2]["reason"] == "missing"
    for data in ({"n": 1}, {"n": 2}):
        meta = {**store.get_meta("a"), "data": data}
        store.put_meta(meta, store.rewrite_meta(meta))
    path.write_bytes(content)
    os.utime(path, (1, 1))
    store.drop("a")
    store.delete_file("a")
    assert on_disk(tmp_path) == {}
    store.close()


# ------------------------------------------------------------ 不是普通文件的


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="没有管道的系统")
def test_a_pipe_among_the_boards_does_not_hold_up_anything(tmp_path):
    """名字像白板的管道：去读会一直等有人往里写。启动、打开、保存都不能停在这里。"""
    store = FileStorage(tmp_path)
    put(store, models.new_board_meta("a", {"name": "甲"}), ink("s1"))
    put(store, models.new_board_meta("b", {"name": "乙"}), ink("s2"))
    store.close()
    store.board_path("b").unlink()
    os.mkfifo(store.board_path("b"))
    os.mkfifo(store.board_path("c"))
    done = []

    def use():
        again = FileStorage(tmp_path)
        done.append(again.ids())
        done.append(again.read_file("b")[2]["reason"])
        again.write_file(models.new_board_meta("c", {}), [ink("s3")])
        done.append(again.read_file("a")[2])
        again.close()

    worker = threading.Thread(target=use, daemon=True)
    worker.start()
    worker.join(20)
    assert done == [["a"], "unreadable", None], "停在管道上了"
    assert [s["id"] for s in read(store.board_path("c"))["strokes"]] == ["s3"]
