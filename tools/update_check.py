#!/usr/bin/env python3
"""让装着的旧版用自带的更新（Sparkle）真的更新一次，再逐笔对照白板。发出一个版本之后跑，要在 macOS 上。

    python tools/update_check.py <旧版的 Whiteboard.app> <alpha 或 stable> <应该更新到的构建号> <输出目录>

旧版放在输出目录里的一份上做，用自己的 HOME 和存储目录，不碰这台机器上已有的白板。
它从线上的 appcast 自己查、自己下载，退出后装上；装完再打开新版，白板和更新前要一样，新版打开之前备份的那一份也要一样，日志里不能有错误。
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PORT = 8938
IDENTIFIER = "local.whiteboard"
ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests/fixtures/compat/data"
# Sparkle 的设置由系统按用户保存，不随 HOME 走，正式版也不会自己下载：用启动参数临时指定，应用不认识的参数会忽略
SPARKLE = ["-SUAutomaticallyUpdate", "YES", "-SUEnableAutomaticChecks", "YES", "-SULastCheckTime"]
SPARKLE += ['<plist version="1.0"><date>2020-01-01T00:00:00Z</date></plist>']


def build(app: Path) -> str:
    try:
        return plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleVersion"]
    except OSError:
        return ""  # 正在换


def wait(check, seconds: float, what: str) -> None:
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() > end:
            raise SystemExit(f"没过：{seconds:.0f} 秒没有等到{what}")
        time.sleep(1)


def answers() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/boards", timeout=5) as response:
            return bool(json.load(response)["boards"])
    except OSError:
        return False


def start(app: Path, home: Path, log: Path) -> subprocess.Popen:
    command = [str(app / "Contents/MacOS/Whiteboard"), "--port", str(PORT), "--no-bonjour", "--no-mdns", *SPARKLE]
    env = {**os.environ, "HOME": str(home), "CFFIXED_USER_HOME": str(home)}
    with log.open("wb") as out:
        process = subprocess.Popen(command, env=env, stdout=out, stderr=subprocess.STDOUT)
    wait(answers, 60, f"应用起来（{log.name}）")
    return process


def stop(process: subprocess.Popen) -> None:
    process.send_signal(signal.SIGTERM)
    process.wait(30)


def contents(data: Path, copy: Path) -> dict:
    """每块白板的设置（名字、文件夹、背景这些）和笔迹。在复制出来的一份上读：打开存储会改索引。"""
    sys.path[:0] = [str(ROOT), str(ROOT / "packages/inksync")]
    from whiteboard.store import BoardStore

    shutil.copytree(data, copy)
    store = BoardStore(copy)
    found = {}
    for meta in store.list_metas():
        whole, strokes = store.load_board(meta["id"])
        found[meta["id"]] = {"meta": {key: whole[key] for key in whole if key != "updated"}, "strokes": strokes}
    return found


def main(old: str, channel: str, wanted: str, out: Path) -> int:
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    app, home = out / "Whiteboard.app", out / "home"
    subprocess.run(["ditto", old, str(app)], check=True)
    settings = home / "Library/Application Support/Whiteboard"
    shutil.copytree(SAMPLE, settings / "data")
    config = {"update_channel": channel, "auto_update": True, "data_dir": str(settings / "data"), "port": PORT}
    (settings / "config.json").write_text(json.dumps(config), "utf-8")
    print("旧版", build(app), flush=True)

    # 装的程序在下载完就启动，那时还没解开：解开的新版放在缓存里，看到它才算准备好
    caches = [base / "Library/Caches" / IDENTIFIER / "org.sparkle-project.Sparkle" for base in (home, Path.home())]

    def ready() -> bool:
        return any(build(found) == wanted for cache in caches for found in cache.rglob("Whiteboard.app"))

    running = start(app, home, out / "old.log")
    try:
        wait(ready, 600, "更新下载、解开")
        time.sleep(5)  # 忽略：没有别的办法知道它验完了签名；没验完就退出的话不会装，下面会等不到
    finally:
        stop(running)
        print("\n".join(line for line in (out / "old.log").read_text("utf-8").splitlines() if "parkle" in line))
    before = contents(settings / "data", out / "before")
    backups = settings / "data/backups/upgrade"
    earlier = set(backups.glob("*"))  # 旧版第一次打开这份数据时也备份过
    try:
        wait(lambda: build(app) == wanted, 90, f"换成 {wanted}（现在是 {build(app)}）")
    except SystemExit:
        about = 'process == "Autoupdate" OR process == "Updater" OR subsystem CONTAINS "sparkle"'
        subprocess.run(["log", "show", "--last", "5m", "--style", "compact", "--predicate", about], check=False)
        print("\n".join(str(found) for cache in caches for found in cache.glob("**/*") if len(found.parts) < 14))
        raise
    subprocess.run(["codesign", "--verify", "--deep", str(app)], check=True)
    print("更新成", build(app), flush=True)

    stop(start(app, home, out / "new.log"))
    after = contents(settings / "data", out / "after")
    made = sorted(set(backups.glob("*")) - earlier)
    kept = contents(made[0], out / "backup") if len(made) == 1 else {}
    print("更新前的备份：", [folder.name for folder in made], f"{len(kept)} 块白板")
    errors = [line for line in (out / "new.log").read_text("utf-8").splitlines() if re.search("ERROR|Traceback", line)]
    changed = [board for board in before if before[board] != after.get(board)]
    print(
        f"{len(before)} 块白板，{sum(len(one['strokes']) for one in before.values())} 笔；不一样的：{changed or '没有'}"
    )
    if kept != before:
        errors.append("备份和更新前不一样")
    print("\n".join(errors) or "备份和更新前一样，新版日志里没有错误")
    return 1 if changed or errors or not before else 0


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4]).resolve()))
