#!/usr/bin/env python3
"""拿打包好的应用跑浏览器测试：测的是用户装上的那个包，不是源代码。发正式版之前在测试 Mac 上跑候选版。

    python tools/packaged_tests.py <Whiteboard.app> [pytest 的参数，例如 --shard 1/3 或 tests/e2e/test_text.py]

每条测试用自己的 HOME 和存储目录启动一次应用（``--headless``），不碰这台机器上已有的配置和白板。
要直接改服务端内部、读服务端日志、先摆好配置的测试文件在这里做不了，不写文件名时自动不选。
"""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = "WB_PACKAGED_APP"
# 用到这些的测试要在同一个进程里拿到服务端
INSIDE = re.compile(
    r"server\.(config|hub|run_coroutine|app|refresh_permissions|_loop|BUILD|save_now|disconnect)\b"
    r"|\bcaplog\b|\bmonkeypatch\b|\bimportlib\b|prepare="
)


class Packaged:
    """和 ``ServerThread`` 一样有 ``port`` 和 ``stop()``，别的都没有。"""

    def __init__(self, tmp_path, port=None):
        home = Path(tmp_path) / "packaged-home"
        home.mkdir(exist_ok=True)
        if not port:
            with socket.socket() as found:
                found.bind(("127.0.0.1", 0))
                port = found.getsockname()[1]
        self.port = port
        self.log = home / "out.log"
        command = [os.environ[APP], "--headless", "--no-bonjour", "--no-mdns"]
        command += ["--port", str(port), "--data-dir", str(home / "data")]
        with self.log.open("ab") as out:
            self.process = subprocess.Popen(
                command,
                env={**os.environ, "HOME": str(home), "CFFIXED_USER_HOME": str(home)},
                stdout=out,
                stderr=subprocess.STDOUT,
                # 后台任务里起的进程默认不理 SIGINT，应用就不会存盘退出
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler),
            )
        self._wait()

    def _wait(self):
        for _ in range(300):
            # 选好的端口可能在应用启动之前被别的连接占掉，应用会改用下一个，写在日志里
            moved = re.findall(r"服务端已就绪：http://[^:]+:(\d+)", self.log.read_text(errors="replace"))
            self.port = int(moved[-1]) if moved else self.port
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/info", timeout=2).close()
                return
            except OSError:  # 忽略：还没起来
                assert self.process.poll() is None, self.log.read_text(errors="replace")[-2000:]
                time.sleep(0.1)
        self.stop()
        raise AssertionError(f"应用没有起来：{self.log.read_text(errors='replace')[-2000:]}")

    def stop(self):
        if self.process.poll() is not None:
            return
        self.process.send_signal(signal.SIGINT)
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def __getattr__(self, name):
        import pytest

        pytest.skip(f"打包的应用里拿不到 server.{name}")


def start_server(tmp_path, port=None, prepare=None):
    if prepare is not None:
        import pytest

        pytest.skip("打包的应用里不能先摆好配置")
    return Packaged(tmp_path, port)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    binary = Path(argv[0]).resolve() / "Contents/MacOS/Whiteboard"
    if not binary.exists():
        print(f"没有这个应用：{binary}", file=sys.stderr)
        return 2
    args = argv[1:]
    if not any(item.startswith("tests/") for item in args):
        files = sorted((ROOT / "tests/e2e").glob("test_*.py"))
        args += [str(path.relative_to(ROOT)) for path in files if not INSIDE.search(path.read_text("utf-8"))]
    paths = [ROOT / "tools", ROOT / "tests", ROOT / "packages/inksync", ROOT]
    env = {**os.environ, APP: str(binary), "PYTHONPATH": os.pathsep.join(map(str, paths))}
    command = [sys.executable, "-m", "pytest", "-q", "-rfEs", "-p", "packaged_tests", *args]
    return subprocess.run(command, cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
else:  # ``-p packaged_tests``：要赶在 e2e/conftest.py 载入之前换掉，等到 pytest_configure 就晚了
    from e2e import support

    support.start_server = start_server
