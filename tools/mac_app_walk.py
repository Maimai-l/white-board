#!/usr/bin/env python3
"""在测试 Mac 上像人一样操作装好的应用：发正式版之前和改了 Mac 界面之后跑。

    python3 tools/mac_app_walk.py <Whiteboard.app> <输出目录>

用 ``agent-desktop``（那台机器上已装好、已授权）按名字找按钮再点，看到的是系统辅助功能读出来的内容：
不往页面里注入脚本，不动鼠标，也不用窗口在最前。应用用自己的 HOME 和存储目录，不碰这台机器上已有的白板；
只操作自己启动的那个进程的窗口。

每一步存一张截图。脚本只核对该有的名字在不在，**排版、重叠、颜色要自己把截图看一遍**。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

PORT = 8959
# 点哪个按钮（依次），之后窗口里必须有这些内容。名字带「…」的点不了：agent-desktop 当成要抢到前台的对话框
STEPS = (
    ("board", (), ("白板库", "导出", "白板设置", "连接其他设备", "钢笔", "荧光笔")),
    ("connect", ("连接其他设备",), ("连接二维码", "在 iPad 上安装白板")),
    ("panel", ("白板设置",), ("其他设备可以", "存储位置", "所有设置…")),
    ("settings", ("白板库", "设置"), ("连接二维码", "其他设备可以", "管理白板", "存储位置", "更改…", "提交反馈…")),
    ("library", ("最近",), ("新建文件夹", "回收站")),
)


def ad(*args: str) -> dict:
    done = subprocess.run(["agent-desktop", *args], capture_output=True, text=True, timeout=60)
    lines = done.stdout.strip().splitlines()
    return json.loads(lines[-1]) if lines else {"ok": False, "error": done.stderr[-300:]}


def names(window: str) -> set:
    found = set()

    def walk(node):
        if isinstance(node, dict):
            found.update(str(node[key]) for key in ("name", "value") if node.get(key))
        for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
            walk(child)

    walk(ad("snapshot", "--window-id", window, "--max-depth", "40", "--timeout-ms", "15000").get("data"))
    return found


def until(check, seconds: float = 15):
    """等 ``check()`` 不为空，返回最后一次的结果。"""
    end = time.monotonic() + seconds
    while not (result := check()) and time.monotonic() < end:
        time.sleep(0.3)
    return result


def click(window: str, label: str) -> str:
    """点名字正好是 ``label`` 的按钮；没点成时返回原因。"""

    def ref():
        found = ad("find", "--window-id", window, "--role", "button", "--name", label, "--exact")
        matches = (found.get("data") or {}).get("matches") or []
        return next((match["ref_id"] for match in matches if match.get("ref_id")), None)

    target = until(ref, 10)
    if not target:
        return f"找不到按钮「{label}」"
    done = ad("click", target)
    return "" if done.get("ok") else f"「{label}」点不了：{done.get('error')}"


def missing(window: str, wanted) -> list:
    seen = names(window)
    return [text for text in wanted if not any(text in name for name in seen)]


def walk(window: str, out: Path) -> list:
    problems = []
    for step, clicks, wanted in STEPS:
        failed = [reason for reason in (click(window, label) for label in clicks) if reason]
        if not failed:
            until(lambda: not missing(window, wanted))
            failed = [f"没有「{text}」" for text in missing(window, wanted)]
        ad("screenshot", "--window-id", window, str(out / f"{step}.png"))
        print(f"{step}：{'；'.join(failed) or '都在'}", flush=True)
        problems += failed
    return problems


def main(app: str, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    home = out / "home"
    home.mkdir(exist_ok=True)
    command = [str(Path(app).resolve() / "Contents/MacOS/Whiteboard"), "--port", str(PORT)]
    command += ["--no-bonjour", "--no-mdns", "--data-dir", str(home / "data")]
    with (out / "app.log").open("wb") as log:
        process = subprocess.Popen(
            command,
            env={**os.environ, "HOME": str(home), "CFFIXED_USER_HOME": str(home)},
            stdout=log,
            stderr=subprocess.STDOUT,
        )

    def window():
        listed = ad("list-windows").get("data") or []
        return next((item["id"] for item in listed if item["pid"] == process.pid), None)

    try:
        found = until(window, 30)
        problems = walk(found, out) if found else ["30 秒没有等到窗口"]
    finally:
        process.send_signal(signal.SIGTERM)
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
    print("没有问题，再看一遍截图" if not problems else f"{len(problems)} 处不对", out)
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], Path(sys.argv[2]).resolve()))
