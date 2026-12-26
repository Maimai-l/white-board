"""用 Bombadil 随机操作白板：点、拖、按键、打字、刷新，每一步页面都不能报错、画布都要在。

    python tools/explore/browser.py [秒数，默认 60] [--role mac|ipad] [--board note|doc] [--out 目录]

规则和操作写在 ``browser.js``。Bombadil 的程序第一次用时下载到 ``~/.cache/whiteboard-explore``，按哈希核对。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import subprocess
import sys
import urllib.request
from pathlib import Path

import server

VERSION = "0.9.0"
SITE = f"https://github.com/antithesishq/bombadil/releases/download/v{VERSION}"
# (系统, 处理器): (文件名, SHA-256)
BUILDS = {
    ("Linux", "x86_64"): ("bombadil-x86_64-linux", "8c5d4a2963a2856931f3251630c5627b8b5e84cd1c5f02f0198f6db23c00b7a4"),
}


def program():
    try:
        name, digest = BUILDS[platform.system(), platform.machine()]
    except KeyError:
        sys.exit(f"browser.py：没有记下 {platform.system()} {platform.machine()} 用的 Bombadil")
    path = Path.home() / ".cache" / "whiteboard-explore" / f"{name}-{VERSION}"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{SITE}/{name}", timeout=120) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != digest:
            sys.exit("browser.py：下载到的 Bombadil 和记下的哈希不一样，没有运行")
        path.write_bytes(data)
        path.chmod(0o755)
    return path


def own_chromium():
    """Playwright 自己装的那一份（CI 的容器里）。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        return playwright.chromium.executable_path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("seconds", nargs="?", type=int, default=60)
    parser.add_argument("--role", choices=["mac", "ipad"], default="mac")
    parser.add_argument("--board", choices=["note", "doc"], default="note")
    parser.add_argument("--out", type=Path, default=Path("test-results") / "explore")
    options = parser.parse_args()
    from e2e.support import chromium_path

    options.out.mkdir(parents=True, exist_ok=True)
    # 页面只连本机；带着代理的设置，浏览器会把本机的请求也送出去
    env = {name: value for name, value in os.environ.items() if not name.lower().endswith("_proxy")}
    env["CHROME"] = str(chromium_path() or own_chromium())
    with server.running() as (address, boards, _):
        page = f"{address}/?role={options.role}&board={boards[options.board]}"
        command = [program(), "browser", "test", "--headless", "--no-sandbox", "--time-limit", f"{options.seconds}s"]
        command += ["--width", "1200", "--height", "800", "--instrument-javascript", ""]
        command += ["--output-path", options.out / f"{options.role}-{options.board}.bin", "--output-path-overwrite"]
        return subprocess.run([*command, page, Path(__file__).with_name("browser.js")], env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
