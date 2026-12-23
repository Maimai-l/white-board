"""存储目录的锁：两个进程不能同时开一个目录；崩溃、网络盘和只读都不能把用户挡在外面。"""

from __future__ import annotations

import errno
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from inksync import dirlock, models
from inksync.dirlock import StorageBusyError
from inksync.storage import FileStorage

PACKAGE = str(Path(dirlock.__file__).resolve().parents[1])

HOLD = """
import sys, time
sys.path.insert(0, sys.argv[1])
from inksync import models
from inksync.storage import FileStorage
store = FileStorage(sys.argv[2])
print("open", flush=True)
sys.stdin.readline()
store.close()
print("closed", flush=True)
time.sleep(60)
"""


@pytest.fixture
def other(tmp_path):
    """另一个打开着 ``tmp_path`` 的进程。"""
    process = subprocess.Popen(
        [sys.executable, "-c", HOLD, PACKAGE, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    assert process.stdout.readline() == b"open\n"
    yield process
    process.kill()
    process.communicate()


def test_a_second_process_is_refused_and_told_why(tmp_path, other):
    began = time.monotonic()
    with pytest.raises(StorageBusyError) as caught:
        FileStorage(tmp_path, lock_wait=0.3)
    assert 0.3 <= time.monotonic() - began < 5
    assert caught.value.holder["pid"] == other.pid
    assert len(str(caught.value).splitlines()) == 2  # 显示在启动失败的窗口里，一行一句


def test_a_killed_process_leaves_no_lock(tmp_path, other):
    other.send_signal(signal.SIGKILL)
    other.wait()
    assert FileStorage(tmp_path, lock_wait=0)._lock.locked


def test_the_lock_is_free_once_the_other_storage_is_closed(tmp_path, other):
    """更新重启：新进程等旧进程存完，不报错。"""
    other.stdin.write(b"\n")
    other.stdin.flush()
    assert FileStorage(tmp_path, lock_wait=10)._lock.locked


def test_the_same_process_may_open_a_directory_twice(tmp_path):
    first, second = FileStorage(tmp_path), FileStorage(tmp_path / ".." / tmp_path.name)
    assert first._lock.locked and second._lock.locked
    first.close()
    first.close()
    # 第二个还开着：别的进程仍然进不来
    script = HOLD.replace("FileStorage(sys.argv[2])", "FileStorage(sys.argv[2], lock_wait=0)")
    refused = subprocess.run([sys.executable, "-c", script, PACKAGE, str(tmp_path)], capture_output=True, text=True)
    assert refused.returncode == 1 and "StorageBusyError" in refused.stderr
    second.close()
    assert not dirlock._held


REFUSED = HOLD.replace("FileStorage(sys.argv[2])", "FileStorage(sys.argv[2], lock_wait=0)").replace(
    "time.sleep(60)", ""
)


def is_refused(root):
    tried = subprocess.run(
        [sys.executable, "-c", REFUSED, PACKAGE, str(root)], capture_output=True, text=True, input=""
    )
    return tried.returncode == 1 and "StorageBusyError" in tried.stderr


@pytest.mark.parametrize("what", ["replaced", "removed"])
def test_the_lock_does_not_depend_on_a_file_that_can_be_replaced(tmp_path, what):
    """同步盘会把目录里的文件换成另一台电脑上的那份，``.lock`` 也不例外。"""
    store = FileStorage(tmp_path)
    if what == "replaced":
        (tmp_path / "theirs").write_text('{"pid": 1, "host": "other-mac"}')
        os.replace(tmp_path / "theirs", tmp_path / ".lock")
    else:
        (tmp_path / ".lock").unlink()
    assert is_refused(tmp_path)
    store.close()
    assert not is_refused(tmp_path)


def test_a_directory_is_the_same_one_whatever_it_is_called(tmp_path):
    """同一个目录换了名字、大小写不同、经过另一个挂载点：认的是目录本身，不是路径。"""
    first = FileStorage(tmp_path / "data")
    (tmp_path / "data").rename(tmp_path / "Data")
    second = FileStorage(tmp_path / "Data", lock_wait=0)
    assert second._lock.locked and is_refused(tmp_path / "Data")
    first.close()
    second.close()
    assert not dirlock._held


def test_a_directory_that_cannot_be_locked_itself_uses_the_file(tmp_path, monkeypatch):
    """有的网络盘只能锁文件，不能锁目录。"""
    import stat

    real = dirlock.fcntl.flock

    def files_only(fd, how):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EBADF, "目录锁不了")
        real(fd, how)

    monkeypatch.setattr(dirlock.fcntl, "flock", files_only)
    first = FileStorage(tmp_path, lock_wait=0)
    assert first._lock.locked
    other = os.open(tmp_path / ".lock", os.O_RDWR)
    with pytest.raises(BlockingIOError):
        real(other, dirlock.fcntl.LOCK_EX | dirlock.fcntl.LOCK_NB)
    os.close(other)
    first.close()


def test_a_storage_that_is_dropped_without_closing_frees_the_lock(tmp_path):
    import gc

    FileStorage(tmp_path)
    gc.collect()
    assert not dirlock._held


def test_garbage_collected_while_another_directory_is_being_locked(tmp_path):
    """回收可能发生在加锁的过程中、同一个线程里：那时放开旧的锁不能等自己，也不能漏放。"""
    script = (
        "import gc, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from pathlib import Path\n"
        "from inksync import dirlock\n"
        "from inksync.storage import FileStorage\n"
        "root = Path(sys.argv[2])\n"
        "gc.disable()\n"
        "store = FileStorage(root / 'old')\n"
        "store.itself = store\n"  # 有引用环，只有垃圾回收才会清掉
        "del store\n"
        "real = dirlock._try_lock\n"
        "dirlock._try_lock = lambda path: (gc.collect(), real(path))[1]\n"
        "new = FileStorage(root / 'new')\n"
        "print(len(dirlock._held), new._lock.locked)\n"
    )
    done = subprocess.run([sys.executable, "-c", script, PACKAGE, str(tmp_path)], capture_output=True, timeout=20)
    assert done.stdout.split() == [b"1", b"True"], done.stderr


@pytest.mark.parametrize("code", [errno.ENOTSUP, errno.ENOLCK, errno.EINVAL])
def test_a_disk_without_locks_opens_anyway(tmp_path, monkeypatch, caplog, code):
    """有些网络盘不支持 flock。"""

    def flock(_fd, _how):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(dirlock.fcntl, "flock", flock)
    store = FileStorage(tmp_path, lock_wait=0)
    assert not store._lock.locked and "不支持锁" in caplog.text
    meta = models.new_board_meta("a", {"name": "甲"})
    store.put_meta(meta, store.write_file(meta, []))
    assert store.read_file("a")[0]["name"] == "甲"
    store.close()


@pytest.mark.parametrize("code", [errno.EROFS, errno.EACCES])
def test_a_read_only_directory_opens_anyway(tmp_path, monkeypatch, caplog, code):
    meta = models.new_board_meta("a", {"name": "甲"})
    store = FileStorage(tmp_path)
    store.put_meta(meta, store.write_file(meta, []))
    store.close()
    real = os.open

    def read_only(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR):
            raise OSError(code, os.strerror(code), str(path))
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", read_only)
    monkeypatch.setattr(os, "access", lambda *_args, **_kwargs: False)
    store = FileStorage(tmp_path, lock_wait=0)
    assert not store._lock.locked and "不加锁打开" in caplog.text
    assert store.read_file("a")[0]["name"] == "甲"


def test_a_lock_inherited_by_an_orphan_does_not_block(tmp_path, caplog):
    """占用者崩溃了，它派生的子进程还拿着锁：不能一直不让打开。"""
    script = (
        "import os, sys, time\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from inksync import dirlock\n"
        "from pathlib import Path\n"
        "lock = dirlock.acquire(Path(sys.argv[2]))\n"
        "child = os.fork()\n"
        "if child == 0:\n"
        "    os.close(1)\n"
        "    time.sleep(60)\n"
        "print(child, flush=True)\n"
        "os._exit(1)\n"
    )
    done = subprocess.run([sys.executable, "-c", script, PACKAGE, str(tmp_path)], stdout=subprocess.PIPE)
    orphan = int(done.stdout)
    try:
        store = FileStorage(tmp_path, lock_wait=0.2)
        assert not store._lock.locked and "已经退出" in caplog.text
    finally:
        os.kill(orphan, signal.SIGKILL)
