"""起一个真的服务端：同一个进程里的（``Server``），或者单独一个进程、能真的杀掉的（``Child``）。

换实现时只换这一份（环境变量 ``WB_FAULT_SERVER``），测试只看 WebSocket 和重开之后的内容。
直接运行这个文件就是那个子进程：``python server_inksync.py <目录> <自动保存间隔> [停在哪]``。
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

from aiohttp import web

from inksync import FileStorage, Hub, Principal, mount

# 写一块白板时可以停住的地方，停住之后由测试杀掉这个进程
STAGES = ("half-written", "written", "renamed")


def _trusted(_request) -> Principal:
    return Principal(id=None, local=True, address="127.0.0.1")


def _app(root: Path, autosave: float) -> tuple:
    hub = Hub(FileStorage(root), autosave=autosave)
    app = web.Application()
    mount(app, hub, authenticate=_trusted)
    return hub, app


class Server:
    """同一个进程里的服务端。``crash`` 时没存的就没了。"""

    def __init__(self, root: Path):
        self.root = root
        self.url = ""

    async def start(self) -> None:
        self.hub, app = _app(self.root, 3600)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{self.runner.addresses[0][1]}/ws"

    async def save(self) -> bool:
        """存一次；全存上了返回 True。"""
        await self.hub.flush()
        return not any(self.hub.runtime(board).dirty for board in self.hub.loaded())

    async def stop(self) -> None:
        await self.runner.cleanup()
        self.hub._io.shutdown(wait=True)
        self.hub.storage.close()

    async def crash(self) -> None:
        async def nothing() -> None:
            return None

        self.hub.flush = nothing
        await self.stop()


class Child:
    """单独一个进程里的服务端。``halt``：写某一块白板写到 :data:`STAGES` 里的那一步时停住
    （目录里出现 ``arm`` 文件之后才算数）。"""

    def __init__(self, root: Path, autosave: float, halt: Optional[str] = None):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        command = [sys.executable, os.fspath(Path(__file__).resolve()), os.fspath(root), str(autosave), halt or ""]
        self.root = root
        self.process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=env)
        self.url = self.wait_for("url").split(" ", 1)[1]

    def wait_for(self, word: str) -> str:
        """子进程打印出以 ``word`` 开头的一行为止。"""
        assert self.process.stdout is not None
        for line in self.process.stdout:
            if line.startswith(word):
                return line.strip()
        raise AssertionError(f"服务端自己退出了，没等到 {word}")

    def arm(self) -> None:
        (self.root / "arm").touch()

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()
        if self.process.stdout:
            self.process.stdout.close()


def _halt_at(stage: str, root: Path) -> None:
    """换掉 os 里的几个函数：写到这一步时打印一行，然后停住不动。"""
    fsync, replace = os.fsync, os.replace

    def halt() -> None:
        print("halted", flush=True)
        threading.Event().wait()

    def slow_fsync(fd: int) -> None:
        armed = (root / "arm").exists()
        if armed and stage == "half-written":
            os.ftruncate(fd, os.fstat(fd).st_size // 2)
            halt()
        fsync(fd)
        if armed and stage == "written":
            halt()

    def slow_replace(src, dst) -> None:
        replace(src, dst)
        if stage == "renamed" and (root / "arm").exists():
            halt()

    os.fsync, os.replace = slow_fsync, slow_replace


async def _serve(root: Path, autosave: float) -> None:
    hub, app = _app(root, autosave)
    hub.on("saved", lambda _board, _meta: print("saved", flush=True))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    print(f"url http://127.0.0.1:{runner.addresses[0][1]}/ws", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    import breakages

    breakages.install_from_env()
    folder = Path(sys.argv[1])
    if sys.argv[3]:
        _halt_at(sys.argv[3], folder)
    asyncio.run(_serve(folder, float(sys.argv[2])))
