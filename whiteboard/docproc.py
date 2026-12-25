"""应用这一边：把读 PDF 的活交给子进程（``docworker``），崩了、卡住了、吃光内存了都只影响这一次调用。

:func:`call` 是唯一的入口，会等到有结果，所以只在工作线程里用。规则：

* 子进程用到才开，开着重复用，``IDLE_SECONDS`` 没事做自己退出。平时只有一个；它忙了
  ``PATIENCE`` 秒还没做完才再开，最多 ``MAX_WORKERS`` 个。同一页一次只做一件，同一份文件最多占
  ``MAX_PER_FILE`` 个：画不动的一页不挡着同一份的别的页，一份画不动的 PDF 不挡着别的文件。
* 每一步（一页，或者一次调用里不分页的部分）有时限，子进程用的内存有上限，超过就结束它。
  取消也一样：调用方给一个 ``threading.Event``，它响了就结束子进程。
* 子进程没说「收到」就不在了（闲够了退出、被系统结束），和这份文件无关，换一个新的重做，不算失败。
  做到一半崩溃的，换一个新的再试一次。
* 失败过的记着（``_Failure``），够了就不再试，直接报错。崩溃、超内存 ``MAX_FAILURES`` 次以后，文件不变就不再试；
  超内存只管一样清楚和更清楚的，低一些的照常画。
* 慢不等于坏：屏幕上的页超时以后隔 ``PAUSE`` 再试，越隔越久，画成功就从头算。一份文件有 ``SLOW_AFTER`` 页超时，
  ``SLOW_FOR`` 秒里这份文件的时限缩短到 ``SHORT_LIMIT``，不用每页都等满。
  给了 ``limit`` 的（导出、量字号）两条都不管：有人专门在等，或者调用方自己处理。

两边用一对套接字说话，每条消息是一段 JSON，见 ``docworker.send``。应用发 ``{"op", "args"}``，子进程先回
``{"taken": true}``（收到了），再回若干条 ``{"at": 页}``（做到哪一页）、``{"got": 值}``（一部分结果）、``{"log": …}``，最后是 ``{"done": 值}``、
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
from typing import IO, Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import docworker, pictureworker
from .docworker import DocError

log = logging.getLogger(__name__)

MAX_WORKERS = 3
MAX_PER_FILE = 2
IDLE_SECONDS = 600
PATIENCE = 1.0
LIMIT = 90.0  # 屏幕上的页面、导入：一步最多这么多秒。正常的大幅图纸有画 40 多秒的
EXPORT_LIMIT = 300.0  # 导出一页的像素多几倍，也没有人盯着这一页等：A1 的矢量图纸要 80 秒
START_LIMIT = 30.0
SHORT_LIMIT = 15.0
SLOW_AFTER = 3
SLOW_FOR = 300.0
PAUSE = 60.0  # 超时一次隔这么久再试，每多一次乘 4
MAX_PAUSE = 3600.0
MAX_FAILURES = 2
MAX_VANISHED = 3  # 一件事最多换这么多次子进程，都没说「收到」就是起不来
MAX_REMEMBERED = 2000
PICTURE_OPS = tuple(operation.__name__ for operation in pictureworker.OPS)
TICK = 0.05  # 等的时候隔这么久看一次时间、内存和取消


def _memory_limit() -> int:
    """子进程最多用多少内存：物理内存的一半，不少于 1.5 GB、不多于 3 GB。

    画一页平常只用几十 MB；A2 的 JPEG 2000 扫描件按 600 dpi 导出要 2.1 GB。
    """
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return max(3 << 29, min(3 << 30, total // 2))


MAX_MEMORY = _memory_limit()


class WorkerGone(DocError):
    """子进程没做完就没了。``why`` 是 ``crash``、``timeout``、``memory``、``cancelled``、``start``（没启动起来）、
    ``known``（以前失败过，这次没有试，``was`` 是以前为什么）或 ``vanished``（没说收到就不在了，只在这个文件里用）；
    ``page`` 是当时在做的那一页（从 0 起），``got`` 是已经交出来的部分结果。"""

    def __init__(
        self,
        why: str,
        page: Optional[int] = None,
        got: Optional[List[Any]] = None,
        detail: str = "",
        op: str = "",
        was: str = "",
    ):
        super().__init__(_told(was or why, page, op))
        self.why, self.page, self.got, self.detail = why, page, got or [], detail


def _told(why: str, page: Optional[int], op: str) -> str:
    """给用户看的话。"""
    if why == "start":
        return "画页面的进程没有启动，重新打开白板后再试"
    if why == "cancelled":
        return "没有做完就取消了"
    if op == "ink":
        return "笔迹画不出来，可以重试一次"
    if op in PICTURE_OPS:
        return "图片打不开，可能已损坏" if why == "crash" else "图片太大，打不开，可以缩小后再试"
    where = "PDF " if page is None else f"PDF 第 {page + 1} 页"
    if why == "timeout":
        return f"{where}太复杂，没有在时限内画完，可以过一会儿再试"
    if why == "memory" and op == "picture":
        return f"{where}要用的内存太多，可以换低一些的清晰度再试"
    return "PDF 打不开，可能已加密或损坏" if page is None else f"{where}读不出来，可能已损坏"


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

    def __init__(self, stops: Stops = ()) -> None:
        started = time.monotonic()
        self.errors = _scratch()  # 崩溃前打印的话，进日志
        self.sock, theirs = socket.socketpair()
        try:
            with theirs:
                # 标准输入这根管道只用来让它知道应用还在（docworker 的 follow）
                self.proc = subprocess.Popen(
                    command(theirs.fileno()),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=self.errors or subprocess.DEVNULL,
                    pass_fds=(theirs.fileno(),),
                )
        except OSError as exc:
            self.sock.close()
            if self.errors is not None:
                self.errors.close()
            raise WorkerGone("start", detail=repr(exc)) from exc
        self.poll = select.poll()
        self.poll.register(self.sock, select.POLLIN)
        self.taken = True  # 手上这件事它说过「收到」没有
        try:
            self._wait(START_LIMIT, stops)
        except WorkerGone as exc:
            if exc.why == "cancelled":
                raise
            raise WorkerGone("start", detail=f"{exc.why} {exc.detail}") from exc
        log.info("docproc：读 PDF 的子进程 %d 开好了，%.0f ms", self.proc.pid, (time.monotonic() - started) * 1000)

    def run(self, op: str, args: Dict[str, Any], blob: bytes, limit: float, stops: Stops) -> Result:
        self.taken = False
        try:
            docworker.send(self.sock, {"op": op, "args": args}, blob)
        except OSError as exc:
            raise self._lost("crash", None, [], repr(exc)) from exc
        return self._wait(limit, stops)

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
            if "taken" in message:
                self.taken, late = True, now + limit
            elif "at" in message:
                page, late = message["at"], now + limit
            elif "got" in message:
                got.append(message["got"])
            elif "log" in message:
                name, level, text = message["log"]
                logging.getLogger(name).log(level, "%s", text)
            elif "refused" in message:
                raise DocError(message["refused"])
            elif "error" in message:
                log.error("docproc：子进程里出错：\n%s", message.get("trace", ""))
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
        said = ""
        if self.errors is not None:
            self.errors.seek(0)
            said = self.errors.read()[-600:].decode("utf-8", "replace").strip()
        self.close()
        if not self.taken and why != "cancelled":
            why = "vanished"
        return WorkerGone(why, page, got, f"{detail}；{said}" if said else detail)

    def close(self) -> None:
        self.sock.close()
        self.proc.stdin.close()  # 它读到结尾就退出
        if self.errors is not None:
            self.errors.close()


def _scratch() -> Optional[IO[bytes]]:
    """一个临时文件。磁盘写满时建不了，返回 None：少几句日志，PDF 还是要能看。"""
    try:
        return tempfile.TemporaryFile()
    except OSError as exc:
        log.warning("docproc：建不了临时文件，子进程崩溃前打印的话记不下来：%s", exc)
        return None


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


class _Failure:
    """一页的一件事是怎么失败的。``scale`` 是当时要多清楚：同样清楚和更清楚的也做不成。"""

    def __init__(self, why: str, scale: float):
        self.why, self.scale, self.count, self.until = why, scale, 0, 0.0

    def again(self) -> None:
        self.count += 1
        self.until = time.monotonic() + min(MAX_PAUSE, PAUSE * 4 ** (self.count - 1))

    def holds(self, scale: float) -> bool:
        """现在要 ``scale`` 这么清楚的，是不是不用试了。"""
        if scale < self.scale:
            return False
        return time.monotonic() < self.until if self.why == "timeout" else self.count >= MAX_FAILURES


class Pool:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._idle: List[Worker] = []
        self._busy: List[Tuple[Optional[str], Optional[int]]] = []  # 正在做的：（文件, 页）
        self._ending = threading.Event()  # 响了：在做的、在等的都不做了，也不接新的，直到 reopen()
        # (文件, 做什么, 页) -> 失败过几次
        self._failures: "OrderedDict[Tuple, List[_Failure]]" = OrderedDict()
        # 文件 -> 画了 LIMIT 秒还没画完的页是什么时候的事
        self._slow: "OrderedDict[Tuple, Dict[Optional[int], float]]" = OrderedDict()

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

        ``path`` 是读哪份文件，``page`` 是哪一页（几页或整份的不给）。``remember`` 为假时失败了不记，由调用方决定
        怎么办。``limit`` 是一步最多多少秒；不给就是屏幕在等，用 ``LIMIT``，超时的规则见文件开头。
        子进程没了抛 :class:`WorkerGone`；它说不行抛 :class:`DocError`，没料到的错抛 ``RuntimeError``。
        """
        name = "笔迹" if path is None else Path(path).name
        file = None if path is None else _identity(path)
        remember = remember and path is not None  # 笔迹每次不一样，没有「同一份」
        screen = remember and limit is None
        pages = _pages(page, args)
        scale = float(args.get("scale") or args.get("width") or 0)
        with self._changed:
            stops = (self._ending,) if cancel is None else (self._ending, cancel)
            short = screen and self._is_slow(file)
        if limit is None:
            limit = min(LIMIT, SHORT_LIMIT) if short else LIMIT
        if path is not None:
            args["path"] = str(path)
        if page is not None:
            args["page"] = page
        for first in (True, False):
            if remember:
                self._refuse_known(name, file, op, pages, scale)
            try:
                done = self._once(op, args, blob, limit, stops)
                break
            except WorkerGone as exc:
                at = page if exc.page is None else exc.page
                level = logging.INFO if exc.why == "cancelled" else logging.ERROR
                log.log(level, "docproc：%s 第 %s 页（%s）%s", name, _human(at), op, _explain(exc))
                if remember and (exc.why in ("crash", "memory") or (exc.why == "timeout" and screen)):
                    self._failed(file, op, at, exc.why, scale, short)
                if not (first and exc.why == "crash"):
                    raise WorkerGone(exc.why, at, exc.got, exc.detail, op) from exc
        if remember:
            self._succeeded(file, op, pages, scale)
        return done

    def _refuse_known(self, name: str, file: Tuple, op: str, pages: Sequence[Optional[int]], scale: float) -> None:
        with self._changed:
            for page in pages:
                for failure in self._failures.get((file, op, page), ()):
                    if failure.holds(scale):
                        log.info(
                            "docproc：%s 第 %s 页（%s）失败过 %d 次（%s），这次不试",
                            name,
                            _human(page),
                            op,
                            failure.count,
                            failure.why,
                        )
                        raise WorkerGone("known", page, op=op, was=failure.why)

    def _failed(self, file: Tuple, op: str, page: Optional[int], why: str, scale: float, short: bool) -> None:
        if why == "crash":
            scale = 0.0  # 崩溃和要多清楚无关
        with self._changed:
            known = _recent(self._failures, (file, op, page), [])
            failure = next((item for item in known if (item.why, item.scale) == (why, scale)), None)
            if failure is None:
                failure = _Failure(why, scale)
                known.append(failure)
            failure.again()
            if why == "timeout" and not short:
                _recent(self._slow, file, {})[page] = time.monotonic()

    def _succeeded(self, file: Tuple, op: str, pages: Sequence[Optional[int]], scale: float) -> None:
        with self._changed:
            self._slow.pop(file, None)
            for page in pages:
                known = self._failures.pop((file, op, page), None)
                left = [failure for failure in known or () if failure.scale > scale]
                if left:
                    self._failures[(file, op, page)] = left

    def _is_slow(self, file: Tuple) -> bool:
        since = time.monotonic() - SLOW_FOR
        return sum(when > since for when in self._slow.get(file, {}).values()) >= SLOW_AFTER

    def _once(self, op: str, args: Dict[str, Any], blob: bytes, limit: float, stops: Stops) -> Result:
        doing = (args.get("path"), args.get("page"))
        worker = self._take(doing, stops)
        keep = False
        try:
            for _ in range(MAX_VANISHED):
                if worker is None:
                    worker = Worker(stops)
                try:
                    done = worker.run(op, args, blob, limit, stops)
                    keep = True
                    return done
                except WorkerGone as exc:
                    if exc.why != "vanished":
                        raise
                    log.info("docproc：子进程 %d 没接这件事就不在了，换一个新的（%s）", worker.proc.pid, exc.detail)
                    worker, gone = None, exc
                except (DocError, RuntimeError):
                    keep = True  # 它好好的，只是这件事做不成
                    raise
            raise WorkerGone("start", detail=gone.detail)
        finally:
            with self._changed:
                self._busy.remove(doing)
                if keep and self._ending.is_set():
                    worker.close()
                elif keep:
                    self._idle.append(worker)
                self._changed.notify_all()

    def _take(self, doing: Tuple[Optional[str], Optional[int]], stops: Stops) -> Optional[Worker]:
        """占一个名额，返回闲着的子进程；要新开的返回 None。"""
        since = time.monotonic()
        file = doing[0]
        with self._changed:
            while True:
                if _stopped(stops):
                    raise WorkerGone("cancelled")
                mine = [busy for busy in self._busy if busy[0] == file]
                if file is None or (doing not in mine and len(mine) < MAX_PER_FILE):
                    waited = time.monotonic() - since
                    room = len(self._busy) < MAX_WORKERS
                    if self._idle or not self._busy or (room and waited >= PATIENCE):
                        break
                # 有人做完会叫醒；另外隔一会儿自己看一眼等够了没有
                self._changed.wait(PATIENCE / 4)
            self._busy.append(doing)
            return self._idle.pop() if self._idle else None

    def close(self, opened: Optional[threading.Event] = None) -> None:
        """结束所有子进程：在做的、排着队的马上不做了，以后来的也不接，直到 :meth:`reopen`。

        ``opened`` 是 :meth:`reopen` 给的。之后又打开过一次的话，只停下在那以前交来的，子进程留给后面那次用。
        """
        with self._changed:
            if opened not in (None, self._ending):
                opened.set()
                self._changed.notify_all()
                return
            self._ending.set()
            idle, self._idle = self._idle, []
            self._changed.notify_all()
        for worker in idle:
            worker.close()

    def reopen(self) -> threading.Event:
        with self._changed:
            self._ending = threading.Event()
            return self._ending


def _pages(page: Optional[int], args: Dict[str, Any]) -> List[Optional[int]]:
    """这次调用会碰到原件的哪几页；``None`` 是还没到哪一页的时候（打开文件）。"""
    if page is not None:
        return [page]
    several = args.get("pages") or [pair[0] for pair in args.get("pairs") or ()]
    return [None, *dict.fromkeys(several)]


def _identity(path: str | Path) -> Tuple:
    """哪一份文件：换了内容就当成另一份，以前的失败不算数。"""
    try:
        stat = os.stat(path)
    except OSError:  # 忽略：文件不在了，打开它的时候会报错
        return (str(path),)
    return (str(path), stat.st_mtime_ns, stat.st_size)


def _recent(table: "OrderedDict[Tuple, Any]", key: Tuple, empty: Any) -> Any:
    """表里的一项，没有就放进 ``empty``；太多时丢掉最久没动过的。"""
    found = table.setdefault(key, empty)
    table.move_to_end(key)
    while len(table) > MAX_REMEMBERED:
        table.popitem(last=False)
    return found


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


def close(opened: Optional[threading.Event] = None) -> None:
    """服务端停下（退出，或者换存储目录）：不等还没画完的页，不然最多要等到时限。排在后面的也不再开始。

    换存储目录时，旧的服务端可能在新的打开之后才停完，所以要交出 :func:`reopen` 给它的那个。
    """
    _pool.close(opened)


def reopen() -> threading.Event:
    """服务端启动：开始接活。返回的东西停下时交给 :func:`close`。"""
    return _pool.reopen()


def call(op: str, *args: Any, **kwargs: Any) -> Result:
    """:meth:`Pool.call`，用应用共用的那几个子进程。"""
    return _pool.call(op, *args, **kwargs)
