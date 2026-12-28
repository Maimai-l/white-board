#!/usr/bin/env python3
"""在测试 Mac 上像人一样操作装好的应用：发正式版之前和改了 Mac 界面之后跑。

    python3 tools/mac_app_walk.py <Whiteboard.app> <输出目录> [<上一个正式版的 Whiteboard.app> [<认领文件>]]

用 ``agent-desktop``（那台机器上已装好、已授权）按名字找按钮再点，看到的是系统辅助功能读出来的内容：
不往页面里注入脚本，不动鼠标，也不用窗口在最前。应用用自己的 HOME 和存储目录，不碰这台机器上已有的白板；
只操作自己启动的那个进程的窗口。

每一步存一张截图。脚本只核对该有的名字在不在，**排版、重叠、颜色要自己把截图看一遍**。

给了上一个正式版，就用同一份白板数据把两版各走一遍，列出所有不一样的地方（docs/backlog/044-compare-with-last-release.md）：
多了、少了哪些名字，截图和导出的 PDF、图片哪里变了（``diff/`` 里新旧并排，挨张看）。认领文件写明每处为什么变，格式见 ``compare_screens.py``；
有一处没有说明，或者有一步没走到，返回值就不是 0。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path

PORT = 8959
ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests/fixtures/compat/data"  # 两版都打开的那几块白板
INK = ROOT / "tests/fixtures/outlines/samples.json"  # 一打开看到的那块：各种笔的标准样例
# 点哪个按钮（依次），之后窗口里必须有这些内容。名字带「…」的点不了：agent-desktop 当成要抢到前台的对话框
STEPS = (
    ("board", (), ("白板库", "导出", "白板设置", "连接其他设备", "钢笔", "荧光笔")),
    ("connect", ("连接其他设备",), ("配对二维码", "配对码", "在 iPad 上安装白板")),
    ("panel", ("白板设置",), ("浏览器访问权限", "存储位置", "所有设置…")),
    (
        "settings",
        ("白板库", "设置"),
        ("已配对设备", "添加设备…", "浏览器访问权限", "管理白板", "存储位置", "更改…", "提交反馈…"),
    ),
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
        (out / f"{step}.json").write_text(json.dumps(sorted(names(window)), ensure_ascii=False), "utf-8")
        print(f"{step}：{'；'.join(failed) or '都在'}", flush=True)
        problems += failed
    return problems


def lay_out(cases: list, across: float = 1000, gap: float = 30, largest: float = 400) -> list:
    """把一笔一笔的样例从左到右、从上到下排开，返回能存进白板文件的笔画。

    比 ``largest`` 大的几笔不放：整页会缩得很小，别的笔迹就看不清。
    """
    sys.path.insert(0, str(ROOT / "packages/inksync"))
    from inksync.codec import encode_points_b64  # 要有 inksync 的依赖

    placed, x, y, tall = [], 0.0, 0.0, 0.0
    for case in cases:
        points = case["p"]
        xs, ys = points[0::3], points[1::3]
        wide, high = max(xs) - min(xs) + case["w"], max(ys) - min(ys) + case["w"]
        if max(wide, high) > largest:
            continue
        if x and x + wide > across:
            x, y, tall = 0.0, y + tall + gap, 0.0
        moved = list(points)
        moved[0::3] = [value - min(xs) + x + case["w"] / 2 for value in xs]
        moved[1::3] = [value - min(ys) + y + case["w"] / 2 for value in ys]
        color = "#ffcc00" if case["tool"] == "highlighter" else "#1b1b1f"
        stroke = {"id": f"ink-{len(placed)}", "tool": case["tool"], "color": color, "w": float(case["w"])}
        stroke |= {"n": len(placed), "dev": "ipad", "p": encode_points_b64(moved)}
        placed.append(stroke | ({"cut": case["cut"]} if case.get("cut") else {}))
        x, tall = x + wide + gap, max(tall, high)
    return placed


def add_ink(data: Path) -> None:
    """放一块写着各种笔迹的白板，让它一打开就在屏幕上：笔迹变了样，截图就不一样。"""
    meta = {"id": "walkink00001", "name": "笔迹", "kind": "board", "background": "blank"}
    meta |= {"created": 1700000700.0, "updated": 1700000700.0}
    board = {"v": 1, "meta": meta, "strokes": lay_out(json.loads(INK.read_text("utf-8"))["cases"])}
    (data / "boards" / f"{meta['id']}.wbz").write_bytes(zlib.compress(json.dumps(board).encode()))
    index = json.loads((data / "index.json").read_text("utf-8"))
    index["boards"].insert(0, meta)
    index["current"] = meta["id"]
    (data / "index.json").write_text(json.dumps(index), "utf-8")


def add_original(data: Path) -> None:
    """样例里那块文档板没有原件，补一份：两页 A4，每页几条横线和一块灰底。"""
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count 2/Kids[3 0 R 5 0 R]>>"]
    for page, tint in enumerate((".85", ".7")):
        rules = " ".join(f"60 {760 - 40 * row} m 535 {760 - 40 * row} l S" for row in range(8))
        drawn = f"{tint} g 60 120 475 200 re f 0 G {rules}".encode()
        parts.append(
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595.28 841.89]/Resources<<>>/Contents %d 0 R>>" % (4 + 2 * page)
        )
        parts.append(b"<</Length %d>>stream\n%s\nendstream" % (len(drawn), drawn))
    body, starts = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        starts.append(len(body))
        body += b"%d 0 obj%s endobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % start for start in starts)
    end = b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF"
    body += end % (len(parts) + 1, table, len(parts) + 1, len(body))
    (data / "docs").mkdir(exist_ok=True)
    (data / "docs/compatdoc001.pdf").write_bytes(body)


def exports(out: Path, port: int = PORT) -> list:
    """每块白板导出成 PDF、写笔迹的那块再导出一张 PNG，按页存成图片，和截图一起比。返回导不出来的。"""
    import pypdfium2 as pdfium  # 只走一遍时不用

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/boards", timeout=20) as response:
        boards = [board["id"] for board in json.load(response)["boards"]]
    asked = [(board, "pdf") for board in boards] + [("walkink00001", "png")]
    problems = []
    for board, kind in asked:
        address = f"http://127.0.0.1:{port}/api/export/{board}"
        body = json.dumps({"format": kind, "frames": "whole" if kind == "png" else "auto"}).encode()
        request = urllib.request.Request(address, body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                got = response.read()
        except OSError as error:
            problems.append(f"{board} 导不出 {kind}：{error}")
            continue
        if kind == "png":
            (out / f"export-{board}.png").write_bytes(got)
            continue
        for number, page in enumerate(pdfium.PdfDocument(got), 1):
            page.render(scale=2).to_pil().convert("RGB").save(out / f"export-{board}-{number}.png")
    return problems


def run(app: str, out: Path, home: Path, export: bool = False) -> list:
    """开着 ``app`` 走一遍，返回不对的地方。``home`` 每次从头建：两版用同一个位置，界面上显示的路径才一样。"""
    shutil.rmtree(out, ignore_errors=True)
    shutil.rmtree(home, ignore_errors=True)
    out.mkdir(parents=True)
    shutil.copytree(SAMPLE, home / "data")
    add_ink(home / "data")
    add_original(home / "data")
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
        """里面的内容读得到的那个窗口：刚启动时列出来的可能还是空的，过一会儿换成另一个。"""
        listed = ad("list-windows").get("data") or []
        return next((item["id"] for item in listed if item["pid"] == process.pid and names(item["id"])), None)

    try:
        found = until(window, 60)
        problems = walk(found, out) if found else ["60 秒没有等到读得到内容的窗口"]
        if not found:
            print(
                ad("list-windows"), *(ad("snapshot", "--window-id", item["id"]) for item in ad("list-windows")["data"])
            )
            subprocess.run(["screencapture", "-x", str(out / "screen.png")], check=False)
        if export and found:
            problems += ["导出：" + reason for reason in exports(out)]
    finally:
        process.send_signal(signal.SIGTERM)
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
    return problems


def renamed(old: Path, new: Path) -> list:
    """每一步多了、少了哪些名字。"""
    found = []
    for step, _, _ in STEPS:
        was, now = (set(json.loads((side / f"{step}.json").read_text("utf-8"))) for side in (old, new))
        found += [f"{step}：少了「{name}」" for name in sorted(was - now)]
        found += [f"{step}：多了「{name}」" for name in sorted(now - was)]
    return found


def main(app: str, out: Path, old: str = "", claims: Path | None = None) -> int:
    problems = run(app, out / "new", out / "home", export=bool(old))
    print("没有问题，再看一遍截图" if not problems else "\n".join([*problems, f"{len(problems)} 处不对"]), out / "new")
    if not old:
        return 1 if problems else 0
    print("上一版：")
    run(old, out / "old", out / "home", export=True)  # 上一版本来就没有的，下面会列成「多了」
    return max(compare(out, claims), 1 if problems else 0)


def compare(out: Path, claims: Path | None) -> int:
    import compare_screens  # 要有 Pillow，只走一遍时不用

    absent = [f"{side}/{step}" for side in ("old", "new") for step, _, _ in STEPS if not whole(out / side / step)]
    if absent:
        print("没走到，没法比：", "、".join(absent))
        return 2
    print("\n".join(renamed(out / "old", out / "new")) or "名字都一样")
    return compare_screens.main(out / "old", out / "new", out / "diff", claims)


def whole(step: Path) -> bool:
    """这一步的截图和名字都存下了。名字是空的说明没读到窗口，不能当成什么都没有。"""
    listed = step.with_suffix(".json")
    return step.with_suffix(".png").exists() and listed.exists() and bool(json.loads(listed.read_text("utf-8")))


if __name__ == "__main__":
    if not 3 <= len(sys.argv) <= 5:
        raise SystemExit(__doc__)
    given = [Path(arg).resolve() for arg in sys.argv[1:]]
    raise SystemExit(main(str(given[0]), given[1], *map(str, given[2:3]), *given[3:]))
