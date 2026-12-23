"""写到一半被杀留下的临时文件：下次打开时清掉，但不动别的进程正在写的。"""

import contextlib
import logging
import os
import subprocess
import sys
import time

import pytest

from inksync import FileStorage

# 往 <目录>/<名字> 写到一半时停住：真的走写文件的那条路，只在落盘那一步停下
WRITER = """
import os, sys, threading
from pathlib import Path
from inksync import storage

def halt(_fd):
    print("halted", flush=True)
    threading.Event().wait()

storage.os.fsync = halt
storage.atomic_write(Path(sys.argv[1]), b"x" * 1000)
"""


@contextlib.contextmanager
def writing(target):
    """另一个进程正在写 ``target``，写到一半。"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    child = subprocess.Popen([sys.executable, "-c", WRITER, str(target)], stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert child.stdout.readline().strip() == "halted"
        yield child
    finally:
        child.kill()
        child.communicate()


def left(folder):
    return sorted(path.name for path in folder.glob(".tmp*"))


def reopen(root):
    FileStorage(root).close()


@pytest.mark.parametrize("name", ["boards/b1.wbz", "space.json"])
def test_what_a_killed_process_left_is_cleared_at_the_next_start(tmp_path, name):
    reopen(tmp_path)
    folder = (tmp_path / name).parent
    with writing(tmp_path / name):
        assert len(left(folder)) == 1
        reopen(tmp_path)
        assert len(left(folder)) == 1  # 那个进程还在写
    reopen(tmp_path)
    assert left(folder) == []


def test_a_write_going_on_in_this_process_is_left_alone(tmp_path, monkeypatch):
    """同一个进程可以重复打开同一个目录：后打开的不能清掉前一个正在写的。"""
    store = FileStorage(tmp_path)
    fsync, opened = os.fsync, []

    def open_again(fd):
        fsync(fd)
        if not opened:
            opened.append(True)
            reopen(tmp_path)
            assert len(left(tmp_path / "boards")) == 1

    monkeypatch.setattr(os, "fsync", open_again)
    store.write_file({"id": "b1", "name": "正在写"}, [])
    assert opened and left(tmp_path / "boards") == []
    assert store.read_file("b1")[0]["name"] == "正在写"
    store.close()


def test_a_file_of_unknown_origin_is_cleared_only_after_a_day(tmp_path):
    """旧版本写的（名字里没有进程号）和别的电脑写的：看不出还在不在写，放了一天的才清。"""
    reopen(tmp_path)
    boards = tmp_path / "boards"
    names = [".tmp-abcd_123", ".tmp-0badc0de-1-abcd_123"]
    for name in names:
        (boards / name).write_bytes(b"half")
    reopen(tmp_path)
    assert left(boards) == sorted(names)
    for name in names:
        os.utime(boards / name, (time.time() - 90000,) * 2)
    reopen(tmp_path)
    assert left(boards) == []


def test_what_cannot_be_cleared_does_not_keep_the_boards_from_opening(tmp_path, monkeypatch, caplog):
    store = FileStorage(tmp_path)
    store.put_meta({"id": "b1", "name": "一"}, store.write_file({"id": "b1", "name": "一"}, []))
    store.close()
    old = tmp_path / "boards" / ".tmp-abcd_123"
    old.write_bytes(b"half")
    os.utime(old, (0, 0))
    unlink = type(old).unlink

    def refuse(self, missing_ok=False):
        if self.name == old.name:
            raise PermissionError(13, "只读")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(type(old), "unlink", refuse)
    with caplog.at_level(logging.WARNING):
        store = FileStorage(tmp_path)
    assert store.get_meta("b1")["name"] == "一" and old.name in caplog.text
    store.close()
