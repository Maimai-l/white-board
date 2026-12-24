"""存放和发送反馈（docs/backlog/030-feedback-and-logs.md）。

点提交时先把要送的几个文件原样写进磁盘，马上返回；之后在后台送。送不出去就按原因等着（没有网络、要登录 GitHub），
隔一段时间再试，间隔逐渐拉长；重启后接着送。每份各等各的，互不挡住。

存放的地方在配置文件旁边的 ``feedback/``，不在存储目录里：那里可能是同步盘或外置盘，还会换。

    feedback/
        <编号>/item.json, report.md, log.txt, screen.png    还没送到的
        .new-…/                                             还没写完的，重启时清掉
        sent.json                                           最近送到的编号，同一份再来时认得出

送到哪里由 ``sender`` 决定（:class:`whiteboard.ghsend.GitHub`），怎么通知页面由 ``routes/feedback.py`` 决定。
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from inksync import dirlock

from . import netinfo
from .ghsend import LOGIN, NETWORK, REPORT, Blocked, Parcel

log = logging.getLogger(__name__)

FOLDER = "whiteboard-feedback"  # 门铃分支里放反馈的文件夹
ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
MAX_TEXT = 20_000
MAX_SCREEN = 20 * 1024 * 1024
MAX_WAITING = 50  # 局域网上的设备都能提交，不限的话能把磁盘写满
SENT_KEPT = 500

SENDING = "sending"
SENT = "sent"

# 没送到时隔多久再试（秒），用完了一直用最后一个
RETRY_AFTER = (15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 900.0)
GLANCE = 5.0  # 等的时候隔多久看一眼：钟走到了没有（Mac 睡过一觉也算）、网络是不是换了
AT_ONCE = 4  # 同时送几份

ITEM = "item.json"
SENT_FILE = "sent.json"
UNFINISHED = ".new-"


class SaveError(Exception):
    """没有存下。``reason``：``full``（磁盘满了）、``unwritable``（写不了）、``too-many``（攒得太多）。"""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class Item:
    """一份反馈。``title`` 是第一行字，``source`` 是从哪种设备提交的，时间都是 Mac 的钟。"""

    id: str
    title: str
    source: str
    submitted: float
    received: float
    folder: str
    comment: str
    files: List[str] = field(default_factory=list)


def new_item(id: str, text: str, source: str, submitted: float, received: float, files: List[str]) -> Item:
    # 编号的一段放进文件夹名：两台设备同一秒提交，也不会进同一个文件夹
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(submitted))
    folder = f"{FOLDER}/{stamp}-{source}-{id.replace('-', '')[:8].lower()}"
    lines = [line for line in text.strip().splitlines() if line.strip()]
    quoted = "\n".join(f"> {line[:200]}" for line in lines[:5])
    return Item(id, lines[0].strip()[:80], source, submitted, received, folder, f"`{folder}/`\n\n{quoted}\n", files)


# ---------------------------------------------------------------------- 磁盘


def _write(path: Path, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _sync_folder(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Outbox:
    """磁盘上还没送到的反馈。都是会等磁盘的函数，在工作线程里调用。"""

    def __init__(self, root: Path):
        self.root = Path(root)

    def save(self, item: Item, files: Dict[str, bytes]) -> None:
        """整份写进临时文件夹再改名，写到一半断电不会留下半份。没存下抛 :class:`SaveError`。"""
        temp = None
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            temp = Path(tempfile.mkdtemp(prefix=UNFINISHED, dir=self.root))
            for name, data in files.items():
                _write(temp / name, data)
            _write(temp / ITEM, json.dumps(asdict(item), ensure_ascii=False, indent=2).encode("utf-8"))
            _sync_folder(temp)
            os.replace(temp, self.root / item.id)
            _sync_folder(self.root)
        except OSError as exc:
            log.error("feedback.Outbox.save：反馈没有存下：%r", exc)
            if temp is not None:
                shutil.rmtree(temp, ignore_errors=True)
            full = exc.errno in (errno.ENOSPC, errno.EDQUOT)
            raise SaveError("full" if full else "unwritable", str(exc)) from exc

    def load(self) -> List[Item]:
        """还没送到的，先提交的在前。没写完的清掉，读不出来的跳过、留在原处。"""
        if not self.root.is_dir():
            return []
        sent = set(self.sent())
        found: List[Item] = []
        for path in sorted(self.root.iterdir()):
            if path.name.startswith(UNFINISHED):
                # 别的进程可能正在写：它写一份用不了一小时
                if time.time() - path.stat().st_mtime > 3600:
                    log.info("feedback.Outbox.load：清掉没写完的 %s", path.name)
                    shutil.rmtree(path, ignore_errors=True)
                continue
            if path.name.startswith(".") or not path.is_dir():
                continue
            if path.name in sent:  # 送到了，删文件夹之前退出的
                shutil.rmtree(path, ignore_errors=True)
                continue
            try:
                item = Item(**json.loads((path / ITEM).read_text("utf-8")))
                missing = [name for name in item.files if not (path / name).is_file()]
                if item.id != path.name or missing or REPORT not in item.files:
                    raise ValueError(f"编号对不上或少了文件 {missing}")
            except (OSError, ValueError, TypeError) as exc:
                log.error("feedback.Outbox.load：%s 读不出来，跳过：%s", path, exc)
                continue
            found.append(item)
        return sorted(found, key=lambda item: item.received)

    def sent(self) -> List[str]:
        try:
            ids = json.loads((self.root / SENT_FILE).read_text("utf-8"))
        except FileNotFoundError:  # 忽略：还没有送到过
            return []
        except (OSError, ValueError) as exc:
            log.warning("feedback.Outbox.sent：读不出送到过哪些：%s", exc)
            return []
        return [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []

    def finish(self, item: Item) -> None:
        """送到了：先记下编号再删，两步之间退出也不会再送。"""
        ids = [known for known in self.sent() if known != item.id] + [item.id]
        temp = self.root / f"{UNFINISHED}sent-{item.id}"
        try:
            _write(temp, json.dumps(ids[-SENT_KEPT:]).encode("utf-8"))
            os.replace(temp, self.root / SENT_FILE)
        except OSError as exc:
            log.warning("feedback.Outbox.finish：记不下 %s 已经送到：%s", item.id, exc)
        shutil.rmtree(self.root / item.id, ignore_errors=True)
        if (self.root / item.id).exists():
            log.warning("feedback.Outbox.finish：%s 送到了，但是删不掉", item.id)


# ---------------------------------------------------------------------- 发送


class Clock:
    """要等的时间都从这里走，测试换成自己拨的钟。"""

    def time(self) -> float:
        return time.time()

    async def wait(self, event: asyncio.Event, seconds: float) -> None:
        """等 ``seconds`` 秒，``event`` 先来就先回。"""
        try:
            await asyncio.wait_for(event.wait(), seconds)
        except asyncio.TimeoutError:  # 忽略：等够了
            pass


class _Entry:
    def __init__(self, item: Item):
        self.item = item
        self.state = SENDING
        self.wake = asyncio.Event()
        self.task: Optional[asyncio.Task] = None


Notify = Callable[[Item, str], Awaitable[None]]


class Feedback:
    """还没送到的反馈，和送它们的任务。除了 ``outbox``，都在事件循环线程上调用。

    ``notify(item, state)`` 在状态变化时调用。状态：``sending``、``network``（等网络）、``login``（等登录 GitHub）、``sent``。
    """

    def __init__(
        self,
        root: Path,
        sender: Any,
        clock: Optional[Clock] = None,
        address: Callable[[], Optional[str]] = netinfo.lan_ip,
    ):
        self.outbox = Outbox(root)
        self.sender = sender
        self.clock = clock or Clock()
        self.address = address
        self.notify: Optional[Notify] = None
        self._entries: Dict[str, _Entry] = {}
        self._sent: Dict[str, None] = {}
        self._saving = asyncio.Lock()
        self._slots = asyncio.Semaphore(AT_ONCE)

    async def start(self) -> None:
        """接着送上次没送完的。"""
        self._sent = dict.fromkeys(await asyncio.to_thread(self.outbox.sent))
        for item in await asyncio.to_thread(self.outbox.load):
            log.info("feedback.start：接着送 %s", item.id)
            self._track(item)

    async def stop(self) -> None:
        tasks = [entry.task for entry in self._entries.values() if entry.task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.sender.close()

    # ------------------------------------------------------------ 给接口用

    def state_of(self, id: str) -> Optional[str]:
        entry = self._entries.get(id)
        if entry is not None:
            return entry.state
        return SENT if id in self._sent else None

    def waiting(self) -> List[Dict[str, Any]]:
        """还没送到的，先提交的在前。"""
        entries = sorted(self._entries.values(), key=lambda entry: entry.item.received)
        return [describe(entry.item, entry.state) for entry in entries]

    async def submit(self, item: Item, files: Dict[str, bytes]) -> str:
        """存下来就返回状态，后台去送。同一个编号只收一次。没存下抛 :class:`SaveError`。"""
        async with self._saving:
            known = self.state_of(item.id)
            if known is not None:
                log.info("feedback.submit：%s 已经收过了", item.id)
                return known
            if len(self._entries) >= MAX_WAITING:
                log.error("feedback.submit：已经有 %d 份没送出去，不再收", len(self._entries))
                raise SaveError("too-many", "没送出去的太多")
            await asyncio.to_thread(self.outbox.save, item, files)
            log.info("feedback.submit：%s 存下了（%s）", item.id, "、".join(sorted(files)))
            self._track(item)
            return SENDING

    async def login(self, done: Callable[[bool], Awaitable[None]]) -> Dict[str, str]:
        """开始登录 GitHub，见 :meth:`ghsend.GitHub.login`。登录好了马上补发，再调 ``done``。"""

        async def finished(ok: bool) -> None:
            if ok:
                self._wake()
            await done(ok)

        return await self.sender.login(finished)

    # ------------------------------------------------------------ 送

    def _track(self, item: Item) -> None:
        entry = self._entries[item.id] = _Entry(item)
        entry.task = asyncio.get_running_loop().create_task(self._run(entry))

    def _wake(self) -> None:
        for entry in self._entries.values():
            entry.wake.set()

    async def _run(self, entry: _Entry) -> None:
        failures = 0
        while True:
            try:
                async with self._slots:
                    await self._send(entry.item)
            except dirlock.StorageBusyError:
                # 忽略：另一个白板应用正在送这一份，acquire 记过日志了；隔一会儿看它送完没有
                await self._pause(entry, RETRY_AFTER[2])
                continue
            except Blocked as exc:
                log.warning("feedback._run：%s 没有送到：%s", entry.item.id, exc)
                reason = exc.reason
            except Exception:  # noqa: BLE001 - 一份出错不能丢了它，也不能停着不送
                log.exception("feedback._run：送 %s 时出错", entry.item.id)
                reason = NETWORK
            else:
                break
            if entry.state != reason:
                entry.state = reason
                await self._tell(entry)
            await self._pause(entry, RETRY_AFTER[min(failures, len(RETRY_AFTER) - 1)])
            failures += 1
        self._entries.pop(entry.item.id, None)
        self._sent[entry.item.id] = None
        entry.state = SENT
        log.info("feedback._run：%s 送到了", entry.item.id)
        self._wake()  # 这份送得出去，等着的那些也马上再试
        await self._tell(entry)

    async def _send(self, item: Item) -> None:
        folder = self.outbox.root / item.id
        # 同时开着两个白板应用（例如一个窗口、一个命令行）时，一份只由一个来送
        try:
            lock = await asyncio.to_thread(dirlock.acquire, folder, 0)
        except FileNotFoundError as exc:
            log.info("feedback._send：%s 不在了，另一个应用已经送完：%s", item.id, exc)
            return
        try:
            files = {name: folder / name for name in item.files}
            # 留出一天：GitHub 和这台 Mac 的钟可能对不上
            await self.sender.deliver(Parcel(item.folder, files, item.comment, item.received - 86400))
            await asyncio.to_thread(self.outbox.finish, item)
        finally:
            lock.release()

    async def _pause(self, entry: _Entry, seconds: float) -> None:
        """等着再试。登录好了、别的送出去了、网络换了，就不等了。"""
        until = self.clock.time() + seconds
        was = self.address()
        while not entry.wake.is_set() and 0 < until - self.clock.time() <= seconds:
            await self.clock.wait(entry.wake, min(GLANCE, until - self.clock.time()))
            now = self.address()
            if now != was and now:
                break
            was = now
        entry.wake.clear()

    async def _tell(self, entry: _Entry) -> None:
        if self.notify is None:
            return
        try:
            await self.notify(entry.item, entry.state)
        except Exception:  # noqa: BLE001 - 页面收不到通知不影响发送，它打开设置时会再问
            log.exception("feedback._tell：%s 的状态没有通知到页面", entry.item.id)


def describe(item: Item, state: str) -> Dict[str, Any]:
    return {
        "id": item.id,
        "state": state,
        "title": item.title,
        "source": item.source,
        "submitted_at": round(item.submitted * 1000),
    }


__all__ = ["LOGIN", "NETWORK", "SENDING", "SENT", "Clock", "Feedback", "Item", "SaveError", "describe", "new_item"]
