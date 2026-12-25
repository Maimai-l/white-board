"""在后台线程里跑 aiohttp 服务，主线程留给 pywebview 窗口。"""

from __future__ import annotations

import asyncio
import errno
import logging
import sqlite3
import threading
from concurrent.futures import CancelledError, Future
from pathlib import Path
from typing import Callable, List, Optional, Set

from aiohttp import web

from . import __version__, backup, startup
from .config import Config
from .netinfo import BonjourService, MDNSAdvertiser, bonjour_default
from .server import HUB_KEY, SPACES_KEY, WEB_KEY, create_app
from .store import BoardStore
from .webbundle import RELOAD

log = logging.getLogger(__name__)

PORT_ATTEMPTS = 20


class NotSaved(RuntimeError):
    """有白板没存进文件，每一块的原因都在日志里。"""


class ServerThread:
    """启动 / 停止服务端，并暴露实际使用的端口。"""

    def __init__(
        self,
        config: Config,
        store: Optional[BoardStore] = None,
        advertise: bool = True,
        bonjour: Optional[bool] = None,
    ):
        self.config = config
        self.store = store
        self.advertise = advertise
        # iPad 外壳靠 _whiteboard._tcp 找到这台 Mac，默认只在 macOS 上注册
        self.bonjour = bonjour_default() if bonjour is None else bonjour
        self.port: int = config.port
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._runner: Optional[web.AppRunner] = None
        self._thread: Optional[threading.Thread] = None
        self._beginning = threading.Lock()  # 线程从存下到启动的那一下：这时 stop() 等不了它（join 会抛错）
        self._locked = threading.Event()  # 存储目录归这个进程了，开始备份
        self._prepared = threading.Event()  # 备份做完（或者没做成）
        self._ready = threading.Event()
        self._stopping = threading.Event()
        self._quit: Optional[asyncio.Event] = None  # 同一件事，服务端线程的事件循环等的是它
        self._error: Optional[BaseException] = None
        self._waiting: Set[Future] = set()  # 别的线程正等着结果的协程，停下时让它们马上失败
        self._closed = False
        self._submitting = threading.Lock()
        self._mdns: Optional[MDNSAdvertiser] = None
        self._mdns_task: Optional[asyncio.Task] = None
        self._bonjour: Optional[BonjourService] = None
        self._bonjour_task: Optional[asyncio.Task] = None
        self.app: Optional[web.Application] = None
        # 换了界面时在服务端的线程里调用，参数是拿 Mac 窗口怎么办（webbundle 的 LEAVE、IF_STUCK、RELOAD）
        self.on_interface: Optional[Callable[[str], None]] = None
        # 启动照常、但要让用户知道的事（备份没做成），窗口打开后显示
        self.notices: List[str] = []

    # --------------------------------------------------------------- 生命周期

    def start(self, timeout: float = 20.0) -> int:
        """启动并等到就绪，返回端口。``timeout`` 从备份做完算起：备份要多久看白板库多大。"""
        if self._thread is None:
            self.begin()
        self._prepared.wait()
        if not self._ready.wait(timeout):
            self.stop(timeout=2.0)
            raise RuntimeError("服务端启动超时")
        self._raise_failure()
        return self.port

    def begin(self) -> None:
        """在后台开始启动，不等它。"""
        with self._beginning:
            self._thread = threading.Thread(target=self._run, name="whiteboard-server", daemon=True)
            self._thread.start()

    def ready_within(self, seconds: float) -> bool:
        """等一会儿，就绪了返回 True；启动失败时抛出原因。"""
        if not self._ready.wait(seconds):
            return False
        self._raise_failure()
        return True

    @property
    def backing_up(self) -> bool:
        return self._locked.is_set() and not self._prepared.is_set()

    def backing_up_after(self, seconds: float) -> bool:
        """等到开始备份，再过 ``seconds`` 秒还没做完返回 True；不用备份、启动失败时返回 False。"""
        self._locked.wait()
        return not self._prepared.wait(seconds)

    def _raise_failure(self) -> None:
        if self._error is not None:
            raise self._error

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._quit = asyncio.Event()
        self._loop = loop
        error: Optional[BaseException] = None
        try:
            loop.run_until_complete(self._serve())
            # 不用 loop.stop() 停：它和启动的最后一步落在同一轮时不起作用，服务端就一直跑下去
            loop.run_until_complete(self._quit.wait())
        except BaseException as exc:  # noqa: BLE001 - 交给主线程报告
            error = exc
        finally:
            try:
                self._fail_waiting()
                loop.run_until_complete(self._shutdown())
            finally:
                loop.close()
                # 失败时先收拾完再报告：换存储目录失败后，主线程马上会用原来的目录再起一个
                self._error = error
                self._prepared.set()
                self._locked.set()
                self._ready.set()

    async def _serve(self) -> None:
        self._give_up_if_stopping()
        data_dir = self.config.data_dir
        lock = startup.open_data_dir(data_dir)
        self._locked.set()
        try:
            try:
                # 换了版本先备份一次白板，再让新代码碰任何文件
                backup.backup_if_upgraded(self.config, __version__, self.notices.append, self._stopping.is_set)
                self._prepared.set()
                self.app = create_app(self.config, self.store)
                self.app[WEB_KEY].on_switch.append(self._interface_switched)
            except (OSError, sqlite3.Error) as exc:
                raise startup.storage_error(data_dir, exc) from exc
        finally:
            lock.release()  # 存储打开以后自己锁着
        # 兜底：万一还有连接没断干净，也不要让关闭卡在默认的 60 秒上
        self._runner = web.AppRunner(self.app, shutdown_timeout=2.0)
        await self._runner.setup()

        last_error: Optional[OSError] = None
        wanted = self.config.requested_port
        for offset in range(PORT_ATTEMPTS):
            port = wanted + offset
            site = web.TCPSite(self._runner, host="0.0.0.0", port=port, reuse_address=True)
            try:
                await site.start()
            except OSError as exc:
                if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                    raise
                last_error = exc
                continue
            self.port = port
            if port != wanted:
                log.warning("端口 %s 被占用，这次改用 %s（不写进配置，下次仍从 %s 开始）", wanted, port, wanted)
            # 页面上给 iPad 的地址、描述文件都读 config.port，要是实际的端口
            self.config.set_bound_port(port)
            break
        else:
            log.error("runner._serve：端口 %s 到 %s 都用不了：%s", wanted, port, last_error)
            taken = f"端口 {wanted} 到 {port} 都被占用"
            raise startup.StartupError(f"{taken}\n退出占用它们的应用后重新打开白板", taken) from last_error

        self._give_up_if_stopping()
        log.info("服务端已就绪：http://0.0.0.0:%s", self.port)
        self._ready.set()

        # mDNS 放到启动完成之后的后台任务里：它是可选的装饰，失败或慢了都不该
        # 影响白板本身（同步版 zeroconf 会阻塞事件循环，绝不能在这里直接调）。
        if self.advertise:
            self._mdns = MDNSAdvertiser(self.port)
            self._mdns_task = asyncio.create_task(self._advertise())
        # 外壳的服务注册同样放在后台：端口已经定下来（顺延之后的值），TXT 里写的
        # 就是实际监听的端口
        if self.bonjour:
            self._bonjour = BonjourService(self.port, __version__)
            self._bonjour_task = asyncio.create_task(self._register_bonjour())

    def _give_up_if_stopping(self) -> None:
        if self._stopping.is_set():
            raise backup.BackupCancelled("还没有启动完就要退出")

    async def _advertise(self) -> None:
        try:
            await self._mdns.start()
        except Exception:  # noqa: BLE001 - 广播异常不能冒泡到服务端
            log.exception("mDNS 广播异常（不影响使用）")

    async def _register_bonjour(self) -> None:
        try:
            await self._bonjour.start()
        except Exception:  # noqa: BLE001 - 注册异常不能冒泡到服务端
            log.exception("Bonjour 注册异常（不影响使用）")

    async def _shutdown(self) -> None:
        if self._bonjour_task is not None:
            self._bonjour_task.cancel()
            self._bonjour_task = None
        if self._bonjour is not None:
            await self._bonjour.stop()
            self._bonjour = None
        if self._mdns_task is not None:
            self._mdns_task.cancel()
            self._mdns_task = None
        if self._mdns is not None:
            await self._mdns.stop()
            self._mdns = None
        if self._runner is not None:
            await self._runner.cleanup()  # 触发 on_cleanup：保存所有白板
            self._runner = None
        if self.app is not None:
            # 存完才关存储：放开存储目录，换了目录之后别的应用就能打开原来的
            for name, space in self.app[SPACES_KEY].hubs().items():
                try:
                    space.storage.close()
                except Exception:  # noqa: BLE001 - 一个关不掉不影响别的
                    log.exception("runner._shutdown：空间 %r 的存储关不掉", name)

    def stop(self, timeout: float = 8.0) -> None:
        self._stopping.set()  # 还在备份的话，做完手上这个文件就停；还没有启动完的，启动到一半就停
        with self._beginning:
            thread, loop = self._thread, self._loop
        if thread is None:
            return
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._quit.set)
            except RuntimeError as exc:
                log.debug("runner.stop：已经停了：%s", exc)  # 启动失败的，自己收拾过了
        thread.join(timeout)
        if thread.is_alive():
            log.error("runner.stop：%s 秒还没有停下，最后的改动可能没有存上", timeout)
        self._loop = None

    # ------------------------------------------------------------------ 工具

    def run_coroutine(self, coro):
        """从主线程往服务端事件循环里丢一个协程。"""
        with self._submitting:
            if self._loop is None or self._closed:
                coro.close()
                raise RuntimeError("服务端未启动")
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            self._waiting.add(future)
        future.add_done_callback(self._waiting.discard)
        return future

    def _fail_waiting(self) -> None:
        with self._submitting:
            self._closed = True
            waiting = list(self._waiting)
        for future in waiting:
            future.cancel()

    @property
    def hub(self):
        return self.app[HUB_KEY] if self.app is not None else None

    def open_file(self, path, folder: str = "", timeout: float = 120.0):
        """在服务端打开一个本地文件（见 ``server.open_local_file``），返回新白板的 meta。"""
        from .server import open_local_file  # noqa: WPS433

        hub = self.hub
        if hub is None:
            raise RuntimeError("服务端未启动")
        return self.run_coroutine(open_local_file(hub, Path(path), folder)).result(timeout)

    def stage_file(self, path, timeout: float = 120.0):
        """在服务端暂存一份本地 PDF（见 ``server.stage_local_file``），返回给导入对话框的信息。"""
        from .server import stage_local_file  # noqa: WPS433

        hub = self.hub
        if hub is None:
            raise RuntimeError("服务端未启动")
        return self.run_coroutine(stage_local_file(hub, Path(path))).result(timeout)

    def refuses_interface(self, patch: int) -> Optional[str]:
        """不能装第 ``patch`` 个界面补丁的原因，能装是 None（``webbundle.WebFiles.refuses``）。"""
        return self.app[WEB_KEY].refuses(patch) if self.app is not None else "服务端未启动"

    def install_interface(self, source: Path, timeout: float = 120.0) -> int:
        """装上一份界面包并换过去，返回补丁号（``webbundle.WebFiles.install``）。"""
        if self.app is None:
            raise RuntimeError("服务端未启动")
        return self.run_coroutine(self.app[WEB_KEY].install(source)).result(timeout)

    def _interface_switched(self, window: str) -> None:
        if self.on_interface is not None:
            self.on_interface(window)

    @property
    def can_restore_interface(self) -> bool:
        """现在用的是界面包，能退回上一版界面。"""
        return self.app is not None and self.app[WEB_KEY].can_restore

    def restore_interface(self, timeout: float = 20.0) -> bool:
        """恢复上一版界面（``webbundle.WebFiles.restore``）。没有可退回的时候返回 False。"""
        return self.run_coroutine(self.app[WEB_KEY].restore()).result(timeout) if self.app is not None else False

    @property
    def unopened_interface(self) -> Optional[int]:
        """正用着、还没在 Mac 窗口里打开过的界面包的补丁号；没有就是 None（见 ``webhang``）。"""
        files = self.app[WEB_KEY] if self.app is not None else None
        return None if files is None or files.current is None or files.opened_in_window else files.current.patch

    def give_up_interface(self, patch: int, why: str, timeout: float = 20.0) -> None:
        """第 ``patch`` 个补丁在 Mac 窗口里打不开：退回上一份，窗口重新载入。"""
        self.run_coroutine(self.app[WEB_KEY].give_up(patch, why, RELOAD)).result(timeout)

    def refresh_permissions(self) -> None:
        """权限设置改了之后调用：已连接的设备立即按新设置生效。"""
        from .server import refresh_permissions  # noqa: WPS433

        if self.app is not None:
            self.run_coroutine(refresh_permissions(self.app)).result(timeout=10)

    def try_save(self, where: str) -> bool:
        """马上保存，返回是不是都存好了。没存好只记日志：调用方还有别的事要做完。"""
        try:
            self.save_now()
        except Exception:  # noqa: BLE001 - 不管什么原因
            log.exception("%s保存失败", where)
            return False
        return True

    def save_now(self) -> None:
        """马上保存全部白板。有没存上的抛 :class:`NotSaved`。"""
        hub = self.hub
        if hub is not None:
            from .server import SPACES_KEY  # noqa: WPS433

            spaces = self.app.get(SPACES_KEY) if self.app is not None else None
            try:
                self.run_coroutine(_call_save(hub, spaces)).result(timeout=10)
            except (RuntimeError, CancelledError):
                if not self._closed or self._thread is None:
                    raise
                # 正在停：停的过程会保存，等它存完
                self._thread.join(10)
                if self._thread.is_alive():
                    raise TimeoutError("10 秒还没有停下") from None


async def _call_save(hub, spaces=None) -> None:
    hub.save_all()
    # save_all 对存不上的白板只记日志。存完马上看，中间不能让别的协程又写进新的笔画
    unsaved = _unsaved(hub.core)
    for name, space in spaces.hubs().items() if spaces is not None else ():
        if name:
            try:
                await space.flush()
            except Exception:  # noqa: BLE001 - 一个空间存不了不影响别的
                log.exception("runner._call_save：空间 %r 没有存完", name)
                unsaved.append(name)
            else:
                unsaved += _unsaved(space)
    if unsaved:
        raise NotSaved(f"{len(unsaved)} 块白板没有保存：{', '.join(unsaved)}")


def _unsaved(core) -> List[str]:
    """该存进文件、却还没存上的白板。只读的、临时的、删掉的本来就不存。"""
    loaded = [(board_id, core.runtime(board_id)) for board_id in core.loaded()]
    return [
        board_id
        for board_id, runtime in loaded
        if runtime.dirty and not (runtime.locked or core.is_transient(board_id) or core.is_deleted(board_id))
    ]
