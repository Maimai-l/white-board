"""应用这一边：把读 PDF 的活交给子进程（``docworker``），崩了、卡住了、吃光内存了都只影响这一次调用。

:func:`call` 是唯一的入口，会等到有结果，所以只在工作线程里用。规则：

* 子进程用到才开，开着重复用，``IDLE_SECONDS`` 没事做自己退出。平时只有一个；它忙了
  ``PATIENCE`` 秒还没做完，别的文件才再开一个，最多 ``MAX_WORKERS`` 个。同一份文件一次只做一件：
  一份画不动的 PDF 最多占住一个，别的照常打开。
* 每一步（一页，或者一次调用里不分页的部分）有时限，子进程用的内存有上限，超过就结束它。
  取消也一样：调用方给一个 ``threading.Event``，它响了就结束子进程。
* 子进程崩溃的，换一个新的再试一次；同一份文件同一页同一件事失败 ``MAX_FAILURES`` 次以后不再试，直接报错。
* 连着超时的文件（``SLOW_AFTER`` 次以后），时限缩短到 ``SHORT_LIMIT``：好的页照常画，坏的页不用每页都等满。

两边用一对套接字说话，每条消息是一段 JSON，见 ``docworker.send``。应用发 ``{"op", "args"}``，子进程回若干条
``{"at": 页}``（做到哪一页）、``{"got": 值}``（一部分结果）、``{"log": …}``，最后是 ``{"done": 值}``、
``{"refused": 给用户看的话}`` 或 ``{"error": 说明}``。画好的图在共享内存里，``done`` 带着它的描述符；
结果是一份文件的，调用方给路径，子进程写。
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import mmap
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import docworker
from .docworker import DocError

log = logging.getLogger(__name__)

MAX_WORKERS = 2
IDLE_SECONDS = 600
PATIENCE = 1.0
LIMIT = 30.0  # 屏幕上的页面、导入：一步最多这么多秒
EXPORT_LIMIT = 120.0  # 导出一页的像素多几倍，也没有人盯着这一页等
START_LIMIT = 30.0
SHORT_LIMIT = 5.0
SLOW_AFTER = 3
MAX_FAILURES = 2
MAX_REMEMBERED = 2000
TICK = 0.05  # 等的时候隔这么久看一次时间、内存和取消


def _memory_limit() -> int:
    """子进程最多用多少内存：物理内存的四分之一，不少于 1 GB、不多于 2 GB。

    画一页平常只用几十 MB；导出 4000 万像素的一页、原件里又是几亿像素的扫描图时要 1 GB 上下。
    """
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return max(1 << 30, min(2 << 30, total // 4))


MAX_MEMORY = _memory_limit()


class WorkerGone(DocError):
    """子进程没做完就没了。``why`` 是 ``crash``、``timeout``、``memory``、``cancelled``、``start``（没启动起来）
    或 ``known``（以前失败过，这次没有试）；``page`` 是当时在做的那一页（从 0 起），``got`` 是已经交出来的部分结果。"""

    def __init__(self, why: str, page: Optional[int] = None, got: Optional[List[Any]] = None, detail: str = ""):
        if why == "start":
            text = "读 PDF 的进程没有启动，重新打开白板后再试"
        elif page is None:
            text = "PDF 打不开，可能已加密或损坏"
        else:
            text = f"PDF 第 {page + 1} 页读不出来，可能已损坏"
        super().__init__(text)
        self.why, self.page, self.got, self.detail = why, page, got or [], detail


class Pixels(NamedTuple):
    """子进程画在共享内存里的一张图。只能 :meth:`image` 一次，它会放掉那块内存。"""

    fd: int
    size: Tuple[int, int]
    stride: int
    mode: str  # pdfium 的：BGR 或 BGRA

    def image(self):
        """拷贝成一张 PIL 图（RGB 或 RGBA）。从 pdfium 画完到这张图，只有这一次拷贝。"""
        from PIL import Image  # noqa: WPS433

        try:
            with mmap.mmap(self.fd, self.stride * self.size[1], prot=mmap.PROT_READ) as shared:
                mode = {"BGR": "RGB", "BGRA": "RGBA"}[self.mode]
                return Image.frombuffer(mode, self.size, shared, "raw", self.mode, self.stride, 1)
        finally:
            os.close(self.fd)


class Result(NamedTuple):
    value: Any
    got: List[Any]
    pixels: Optional[Pixels]


def result(value: Any, got: List[Any], fd: Optional[int]) -> Result:
    if fd is None:
        return Result(value, got, None)
    return Result(value, got, Pixels(fd, tuple(value["size"]), value["stride"], value["mode"]))


# ------------------------------------------------------------------ 一个子进程


def command(fd: int) -> List[str]:
    args = [docworker.FLAG, str(fd), str(IDLE_SECONDS)]
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    run = Path(__file__).resolve().parents[1] / "run.py"
    return [sys.executable, str(run), *args]


Stops = Sequence[threading.Event]  # 其中一个响了就不做了


def _stopped(stops: Stops) -> bool:
    return any(event.is_set() for event in stops)


class Worker:
    """一个开着的子进程。一次只能有一个线程用它（:class:`Pool` 管）。"""

    def __init__(self) -> None:
        started = time.monotonic()
        self.errors = tempfile.TemporaryFile()  # 崩溃前打印的话，进日志
        self.sock, theirs = socket.socketpair()
        try:
            with theirs:
                # 标准输入这根管道只用来让它知道应用还在（docworker 的 follow）
                self.proc = subprocess.Popen(
                    command(theirs.fileno()),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=self.errors,
                    pass_fds=(theirs.fileno(),),
                )
        except OSError as exc:
            self.sock.close()
            self.errors.close()
            raise WorkerGone("start", detail=repr(exc)) from exc
        self.poll = select.poll()
        self.poll.register(self.sock, select.POLLIN)
        self.used = False
        try:
            self._wait(START_LIMIT)
        except WorkerGone as exc:
            raise WorkerGone("start", detail=f"{exc.why} {exc.detail}") from exc
        log.info("docproc：读 PDF 的子进程 %d 开好了，%.0f ms", self.proc.pid, (time.monotonic() - started) * 1000)

    def run(self, op: str, args: Dict[str, Any], blob: bytes, limit: float, stops: Stops) -> Result:
        try:
            docworker.send(self.sock, {"op": op, "args": args}, blob)
        except OSError as exc:
            raise self._lost("crash", None, [], repr(exc)) from exc
        done = self._wait(limit, stops)
        self.used = True
        return done

    def _wait(self, limit: float, stops: Stops = ()) -> Result:
        page: Optional[int] = None
        got: List[Any] = []
        now = time.monotonic()
        late, look = now + limit, now + TICK
        while True:
            ready = self.poll.poll(TICK * 1000)
            now = time.monotonic()
            if now >= look:
                look = now + TICK
                used = memory_of(self.proc.pid)
                if used > MAX_MEMORY:
                    raise self._lost("memory", page, got, f"{used >> 20} MB")
                if _stopped(stops):
                    raise self._lost("cancelled", page, got)
                if not ready and now > late:
                    raise self._lost("timeout", page, got, f"{limit:g} 秒")
            if not ready:
                continue
            try:
                received = docworker.receive(self.sock)
            except (OSError, EOFError) as exc:
                raise self._lost("crash", page, got, repr(exc)) from exc
            if received is None:
                raise self._lost("crash", page, got)
            message, _blob, fd = received
            if "at" in message:
                page, late = message["at"], now + limit
            elif "got" in message:
                got.append(message["got"])
            elif "log" in message:
                name, level, text = message["log"]
                logging.getLogger(name).log(level, "%s", text)
            elif "refused" in message:
                raise DocError(message["refused"])
            elif "error" in message:
                raise RuntimeError(message["error"])
            elif "ready" in message or "done" in message:
                return result(message.get("done"), got, fd)

    def _lost(self, why: str, page: Optional[int], got: List[Any], detail: str = "") -> WorkerGone:
        if why != "crash":
            self.proc.kill()
        try:
            code = self.proc.wait(5)
        except subprocess.TimeoutExpired:  # 忽略：套接字断了，进程却没退出，结束它就是
            self.proc.kill()
            code = self.proc.wait()
        if why == "crash":
            detail = f"{_exit_name(code)} {detail}".strip()
        self.errors.seek(0)
        said = self.errors.read()[-600:].decode("utf-8", "replace").strip()
        self.close()
        return WorkerGone(why, page, got, f"{detail}；{said}" if said else detail)

    @property
    def retired(self) -> bool:
        """闲够久、自己正常退出了。"""
        return self.used and self.proc.returncode == 0

    def close(self) -> None:
        self.sock.close()
        self.proc.stdin.close()  # 它读到结尾就退出
        self.errors.close()


def _exit_name(code: int) -> str:
    # macOS 上崩溃时以信号的编号退出（docworker._crash_quietly），别处是被信号结束
    names = {int(getattr(signal, name)): name for name in docworker.CRASHES}
    if -code in signal.valid_signals():
        return signal.Signals(-code).name
    return names.get(code) or f"退出码 {code}"


_DARWIN = sys.platform == "darwin"


def memory_of(pid: int) -> int:
    """一个进程占着多少内存（字节），包括换到磁盘上的、压缩了的。看不到（刚退出）是 0。"""
    if _DARWIN:
        info = (ctypes.c_uint64 * 32)()  # struct rusage_info_v0：16 字节的 uuid，第 8 个数是 ri_phys_footprint
        failed = ctypes.CDLL(None).proc_pid_rusage(pid, 0, ctypes.byref(info))
        return 0 if failed else info[2 + 7]
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as handle:
            lines = [line.split() for line in handle if line.startswith(("VmRSS:", "VmSwap:"))]
    except OSError:  # 忽略：进程刚退出，或者这个系统没有 /proc；时限仍然管着它
        return 0
    return sum(int(line[1]) for line in lines) << 10


# ------------------------------------------------------------------ 几个子进程


class Pool:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._idle: List[Worker] = []
        self._running = 0
        self._files: Set[str] = set()  # 正在读的文件
        self._ending = threading.Event()  # 响了：现在在做的、在等的都不做了
        # 失败过几次：(文件, 页, 做什么) -> 次数；文件 -> 超时、超内存的次数
        self._failures: "OrderedDict[Tuple, int]" = OrderedDict()
        self._slow: "OrderedDict[Tuple, int]" = OrderedDict()

    def call(
        self,
        op: str,
        path: Optional[str | Path] = None,
        page: Optional[int] = None,
        limit: Optional[float] = None,
        blob: bytes = b"",
        remember: bool = True,
        cancel: Optional[threading.Event] = None,
        **args: Any,
    ) -> Result:
        """让子进程做 ``docworker.OPS`` 里的一件事，等到做完。

        ``path`` 是读哪份文件，``page`` 是哪一页（整份的不给）。``remember`` 为假时失败了不记、不重试，
        由调用方决定怎么办。``limit`` 是一步最多多少秒，默认 ``LIMIT``。子进程没了抛 :class:`WorkerGone`；它说不行抛 :class:`DocError`，
        没料到的错抛 ``RuntimeError``。
        """
        limit = LIMIT if limit is None else limit
        name = "笔迹" if path is None else Path(path).name
        file = ("",) if path is None else _identity(path)
        key = (file, page, op)
        remember = remember and path is not None  # 笔迹每次不一样，没有「同一份」
        with self._changed:
            failures = self._failures.get(key, 0)
            stops = (self._ending,) if cancel is None else (self._ending, cancel)
            if self._slow.get(file, 0) >= SLOW_AFTER:
                limit = min(limit, SHORT_LIMIT)
        if failures >= MAX_FAILURES:
            log.info("docproc：%s 第 %s 页（%s）失败过 %d 次，不再试", name, _human(page), op, failures)
            raise WorkerGone("known", page)
        if path is not None:
            args["path"] = str(path)
        if page is not None:
            args["page"] = page
        while True:
            try:
                done = self._once(op, args, blob, limit, stops)
            except WorkerGone as exc:
                at = page if exc.page is None else exc.page
                level = logging.INFO if exc.why == "cancelled" else logging.ERROR
                log.log(level, "docproc：%s 第 %s 页（%s）%s", name, _human(at), op, _explain(exc))
                with self._changed:
                    if path is not None and exc.why in ("timeout", "memory"):
                        _count(self._slow, file)
                    if remember and exc.why in ("crash", "timeout", "memory"):
                        failures = _count(self._failures, key)
                if remember and exc.why == "crash" and failures < MAX_FAILURES:
                    continue
                raise WorkerGone(exc.why, at, exc.got, exc.detail) from exc
            with self._changed:
                self._failures.pop(key, None)
            return done

    def _once(self, op: str, args: Dict[str, Any], blob: bytes, limit: float, stops: Stops) -> Result:
        file = args.get("path")
        worker = self._take(file, stops)
        keep = False
        try:
            while True:
                if worker is None:
                    worker = Worker()
                try:
                    done = worker.run(op, args, blob, limit, stops)
                    keep = True
                    return done
                except WorkerGone:
                    if not worker.retired:
                        raise
                    worker = None  # 交给它的那一刻它正好闲够了退出，换一个新的
                except (DocError, RuntimeError):
                    keep = True  # 它好好的，只是这件事做不成
                    raise
        finally:
            with self._changed:
                self._running -= 1
                self._files.discard(file)
                if keep:
                    self._idle.append(worker)
                self._changed.notify_all()

    def _take(self, file: Optional[str], stops: Stops) -> Optional[Worker]:
        """占一个名额，返回闲着的子进程；要新开的返回 None。"""
        since = time.monotonic()
        with self._changed:
            while True:
                if _stopped(stops):
                    raise WorkerGone("cancelled")
                if file is None or file not in self._files:
                    waited = time.monotonic() - since
                    if self._idle or not self._running or (self._running < MAX_WORKERS and waited >= PATIENCE):
                        break
                # 有人做完会叫醒；另外隔一会儿自己看一眼等够了没有
                self._changed.wait(PATIENCE / 4)
            self._running += 1
            if file is not None:
                self._files.add(file)
            return self._idle.pop() if self._idle else None

    def close(self) -> None:
        """结束所有子进程，还在做的马上不做了。以后再用会重新开。"""
        with self._changed:
            self._ending.set()
            self._ending = threading.Event()
            idle, self._idle = self._idle, []
            self._changed.notify_all()
        for worker in idle:
            worker.close()


def _identity(path: str | Path) -> Tuple:
    """哪一份文件：换了内容就当成另一份，以前的失败不算数。"""
    try:
        stat = os.stat(path)
    except OSError:  # 忽略：文件不在了，打开它的时候会报错
        return (str(path),)
    return (str(path), stat.st_mtime_ns, stat.st_size)


def _count(table: "OrderedDict[Tuple, int]", key: Tuple) -> int:
    table[key] = table.get(key, 0) + 1
    table.move_to_end(key)
    while len(table) > MAX_REMEMBERED:
        table.popitem(last=False)
    return table[key]


def _human(page: Optional[int]) -> str:
    return "?" if page is None else str(page + 1)


def _explain(gone: WorkerGone) -> str:
    why = {
        "crash": "让子进程崩溃了",
        "timeout": "太久没有做完，已经结束子进程",
        "memory": "用的内存太多，已经结束子进程",
        "cancelled": "取消了，已经结束子进程",
        "start": "没有做：子进程没有启动起来",
    }[gone.why]
    return f"{why}（{gone.detail}）" if gone.detail else why


_pool = Pool()
atexit.register(lambda: _pool.close())


def close() -> None:
    """应用要退出了（或者换存储目录，服务端重开）：不等还没画完的页，不然最多要等到时限。"""
    _pool.close()


def call(op: str, *args: Any, **kwargs: Any) -> Result:
    """:meth:`Pool.call`，用应用共用的那几个子进程。"""
    return _pool.call(op, *args, **kwargs)
