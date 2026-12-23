"""存储的契约（接口见 seams.py）。``xfail(strict=True)`` 的写法和 test_kernel_contract.py 一样。

写到一半被杀在 tests/fault/test_power_cut.py：那要另起进程。
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys

import ink
import pytest
from ink import by_id, stroke, text

A, B = "a1", "b1"
CANVAS = {"mode": "fixed", "width": 800.0, "height": 600.0}
INK = [
    stroke("a", n=0, m=[[5.0, 0.0, 0.0, 20.0, 0.0]]),
    {**text("t", "买牛奶\n和鸡蛋"), "n": 3},
    stroke("b", 30, n=7, cut=2),
]


def todo(reason):
    return pytest.mark.xfail(strict=True, reason=reason, raises=AssertionError)


def new_meta(name="一", **extra):
    background = {"pattern": "lines", "paper": "#fffff0"}
    layers = [{"src": "/static/q.png", "x": 0.0, "y": 0.0, "width": 800.0}]
    return {
        "name": name,
        "created": 1000.0,
        "updated": 2000.0,
        "canvas": CANVAS,
        "background": background,
        "layers": layers,
        "data": {"folder": "数学"},
        **extra,
    }


def same_meta(meta, expected):
    return {key: meta[key] for key in expected} == expected


@pytest.fixture
def open_at(adapter):
    """开着的存储，测试结束时都关掉。"""
    stores = []

    def open_storage(root):
        stores.append(adapter.open_storage(root))
        return stores[-1]

    yield open_storage
    for store in stores:
        store.close()


@contextlib.contextmanager
def held_elsewhere(adapter, root):
    """另一个进程正开着 ``root``。"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    child = subprocess.Popen(
        adapter.storage_child(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env
    )
    try:
        yield child, child.stdout.readline().strip()
    finally:
        child.kill()
        child.communicate()


@contextlib.contextmanager
def unreadable(path):
    """文件暂时打不开（外置盘没挂上、权限）：名字还在，内容读不到。用 root 跑测试时去掉权限没有用，
    所以换成一个同名的目录。"""
    aside, stat = path.with_name("aside"), path.stat()
    path.rename(aside)
    path.mkdir()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    try:
        yield
    finally:
        path.rmdir()
        aside.rename(path)


def file_of(root, board):
    (path,) = [path for path in root.rglob("*") if path.is_file() and path.stem == board]
    return path


# ------------------------------------------------------------ 写和读


def test_what_was_committed_is_read_back(open_at, tmp_path):
    store = open_at(tmp_path)
    assert store.boards() == {} and store.read(B) is None
    done = store.commit(B, new_meta(), INK, None)
    for storage in (store, None):
        if storage is None:
            store.close()
            storage = open_at(tmp_path)
        document = storage.read(B)
        assert (document.problem, document.version, document.strokes) == (None, done.version, INK)
        assert same_meta(document.meta, new_meta())
        assert list(storage.boards()) == [B] and same_meta(storage.boards()[B], new_meta())


def test_each_commit_is_a_new_version_of_the_whole_board(open_at, tmp_path):
    store = open_at(tmp_path)
    first = store.commit(B, new_meta("一"), INK, None)
    second = store.commit(B, new_meta("二"), INK[:1], first.version)
    assert second.version != first.version and not second.conflict
    document = store.read(B)
    assert (document.version, document.strokes, document.meta["name"]) == (second.version, INK[:1], "二")
    assert store.boards()[B]["name"] == "二"


def test_nothing_handed_over_changes_the_storage(open_at, tmp_path):
    store = open_at(tmp_path)
    strokes = [stroke("a", n=0)]
    store.commit(B, new_meta(), strokes, None)
    strokes[0]["p"][0] = 999.0
    store.boards()[B]["data"]["folder"] = "别的"
    store.read(B).meta["data"]["folder"] = "别的"
    assert store.boards()[B]["data"] == store.read(B).meta["data"] == {"folder": "数学"}
    assert store.read(B).strokes[0]["p"][0] == 0.0


def test_a_deleted_board_stays_deleted(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(A, new_meta("留着"), [], None)
    store.commit(B, new_meta(), INK, None)
    assert store.delete(B) and not store.delete(B)
    assert store.read(B) is None and list(store.boards()) == [A]
    store.close()
    again = open_at(tmp_path)
    assert again.read(B) is None and list(again.boards()) == [A]


def test_files_that_came_and_went_while_it_was_closed_are_noticed(open_at, tmp_path):
    here, there = open_at(tmp_path / "here"), open_at(tmp_path / "there")
    here.commit(A, new_meta("会不见"), [], None)
    there.commit(B, new_meta("别处来的"), INK, None)
    here.close()
    came = file_of(tmp_path / "there", B)
    gone = file_of(tmp_path / "here", A)
    came.rename(gone.with_name(came.name))
    gone.unlink()
    again = open_at(tmp_path / "here")
    assert {board: meta["name"] for board, meta in again.boards().items()} == {B: "别处来的"}
    assert again.read(B).strokes == INK


# ------------------------------------------------------------ 失败必须返回


def test_a_commit_that_failed_says_so_and_leaves_the_last_one(open_at, tmp_path):
    store = open_at(tmp_path)
    done = store.commit(B, new_meta("一"), INK, None)
    files = sorted(ink.files_under(tmp_path))
    big = [stroke("big", points=3000, n=0)]
    with ink.full_disk(), pytest.raises(Exception):  # noqa: B017 - 哪种异常都行，不能是照常返回
        store.commit(B, new_meta("二"), big, done.version)
    # 没写成的那一半也不留在盘上
    assert sorted(ink.files_under(tmp_path)) == files
    assert store.read(B).strokes == INK and store.boards()[B]["name"] == "一"
    again = store.commit(B, new_meta("三"), big, done.version)
    assert store.read(B).version == again.version and store.read(B).strokes == big
    store.close()
    assert open_at(tmp_path).boards()[B]["name"] == "三"


def test_a_board_that_could_not_be_made_is_not_in_the_list(open_at, tmp_path):
    store = open_at(tmp_path)
    with ink.full_disk(), pytest.raises(Exception):  # noqa: B017 - 同上
        store.commit(B, new_meta(), [stroke("big", points=3000, n=0)], None)
    assert store.boards() == {} and store.read(B) is None
    store.close()
    assert open_at(tmp_path).boards() == {}


def test_a_damaged_file_is_reported_and_left_alone(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(B, new_meta(), INK, None)
    store.close()
    path = file_of(tmp_path, B)
    path.write_bytes(path.read_bytes()[:-20])
    broken = path.read_bytes()
    again = open_at(tmp_path)
    assert B in again.boards() and again.read(B).problem
    again.close()
    assert path.read_bytes() == broken


@todo("033 的 A6：文件不在时当成空白板")
def test_a_file_that_is_missing_for_a_while_is_not_an_empty_board(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(B, new_meta(), INK, None)
    file_of(tmp_path, B).rename(tmp_path / "aside")
    assert store.read(B).problem


@todo("033 的 A7：启动时读不出来的那一次，空的元数据留在索引里")
def test_a_file_that_was_unreadable_at_start_is_read_again_later(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(B, new_meta(), INK, None)
    store.close()
    for index in tmp_path.glob("index*"):
        index.unlink()  # 让启动时非读文件不可
    with unreadable(file_of(tmp_path, B)):
        open_at(tmp_path).close()
    assert same_meta(open_at(tmp_path).boards()[B], new_meta())


@todo("034 存储「不露路径」：打不开的原因里带着这台电脑上的完整路径，会随快照发给每台设备（033 的 C6）")
def test_the_reason_a_board_cannot_be_read_does_not_show_a_path(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(B, new_meta(), INK, None)
    with unreadable(file_of(tmp_path, B)):
        problem = store.read(B).problem
    assert problem and str(tmp_path) not in str(problem)


# ------------------------------------------------------------ 版本不符两份都留


def commits_then_someone_else_writes(open_at, root):
    store = open_at(root)
    mine = store.commit(B, new_meta(), [stroke("old", n=0)], None)
    path = file_of(root, B)
    other = open_at(root.parent / "elsewhere")
    other.commit(B, new_meta("外面改的"), [stroke("theirs", n=0)], None)
    path.write_bytes(file_of(root.parent / "elsewhere", B).read_bytes())
    later = path.stat().st_mtime_ns + 5_000_000_000
    os.utime(path, ns=(later, later))
    return store, mine


@todo("033 的 A5：开着时文件被外部改了，下次保存直接盖掉")
def test_a_file_changed_by_someone_else_is_not_written_over(open_at, tmp_path):
    store, mine = commits_then_someone_else_writes(open_at, tmp_path / "data")
    done = store.commit(B, new_meta(), [stroke("old", n=0), stroke("mine", n=1)], mine.version)
    assert done.conflict and done.kept_as in store.boards()
    assert contents(store) == [["mine", "old"], ["theirs"]]


def contents(store):
    return sorted(sorted(by_id(store.read(board).strokes)) for board in store.boards())


@todo("034 存储的 commit(id, 内容, 期望版本)：现在写的时候不能说「这里应该还没有」，已经有的直接盖掉（第 11 条）")
def test_a_new_board_does_not_replace_one_that_is_there(open_at, tmp_path):
    store = open_at(tmp_path)
    store.commit(B, new_meta(), [stroke("theirs", n=0)], None)
    store.commit(B, new_meta(), [stroke("mine", n=0)], None)
    assert contents(store) == [["mine"], ["theirs"]]


# ------------------------------------------------------------ 独占目录锁


@todo("033 的 A4：两个进程能同时开一个目录，后存的盖掉先存的")
def test_a_second_program_cannot_open_the_same_directory(adapter, tmp_path):
    with held_elsewhere(adapter, tmp_path) as (_child, said):
        assert said == "opened"
        refused = None
        try:
            adapter.open_storage(tmp_path).close()
        except Exception as exc:  # noqa: BLE001 - 哪种异常都行，要的是说明原因、不启动
            refused = exc
        assert refused is not None and str(refused)


def test_a_directory_can_be_opened_again_after_the_holder_was_killed(adapter, open_at, tmp_path):
    with held_elsewhere(adapter, tmp_path) as (child, said):
        assert said == "opened"
        child.kill()
        child.wait()
        open_at(tmp_path).commit(B, new_meta(), INK, None)


def test_a_directory_can_be_opened_again_after_it_was_closed(open_at, tmp_path):
    for i in range(3):
        store = open_at(tmp_path)
        store.commit(f"b{i}", new_meta(), INK, None)
        assert len(store.boards()) == i + 1
        store.close()
