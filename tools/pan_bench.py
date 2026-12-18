"""量 iPad 上拖动、翻页卡不卡：拖动过程中每一帧花多久。

在 Chromium 里开一个 iPad 大小（1180×820、两倍像素）的触摸页面，CPU 放慢 4 倍（接近 iPad 上 Safari
画这么大一块画布的速度），然后：

- 大白板：铺满约 1500 笔手写，一根手指拖着平移；
- 文档板：导入一份 12 页的 PDF，每页写几十笔，一根手指往上翻页。

打印拖动期间相邻两帧的间隔（中位数、95 分位、最长）和每帧画布重画花的时间。
数字只用来前后对比，不当绝对值：真机上的快慢以发版检查表里的真机为准。

用法::

    python tools/pan_bench.py            # 两种都量
    python tools/pan_bench.py board      # 只量大白板
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from playwright.sync_api import sync_playwright  # noqa: E402

from e2e.support import TABLET_UA, chromium_path, touch_frames, wait_online  # noqa: E402
from e2e.test_doc_pages import pdf_base64  # noqa: E402
from fixtures.recorded_strokes import REAL_FAST_STROKE  # noqa: E402

PORT = 8975
DROP_FILE = """([name, type, b64]) => {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const file = new File([bytes], name, { type });
  const data = new DataTransfer();
  data.items.add(file);
  document.getElementById('stage').dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true }));
}"""

# 一笔手写：真机录的那一笔缩到字的大小
GLYPH = [(x / 2667 * 40, y / 710 * 30, p) for x, y, p in REAL_FAST_STROKE]

SEED = """([glyph, cols, rows, gap, ox, oy]) => {
  const strokes = [];
  let n = 0;
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const p = [];
    for (const [x, y, pr] of glyph) p.push(ox + c * gap + x, oy + r * gap * 1.2 + y, pr);
    strokes.push({ id: `bench-${Date.now()}-${n++}`, tool: 'pen', color: '#1c1c1e', w: 3, p });
  }
  whiteboard.insertStrokes(strokes);
  return strokes.length;
}"""

RECORD = """() => {
  window.__frames = [];
  window.__ticks = [];
  const r = whiteboard.renderer;
  if (!r.__wrapped) {
    const tick = r.tick.bind(r);
    r.tick = () => { const t = performance.now(); tick(); window.__ticks.push(performance.now() - t); };
    r.__wrapped = true;
  }
  window.__stats = Object.assign({}, r.stats || {});
  const loop = (t) => { window.__frames.push(t); if (window.__recording) requestAnimationFrame(loop); };
  window.__recording = true;
  requestAnimationFrame(loop);
}"""

STOP = """() => {
  window.__recording = false;
  const f = window.__frames;
  const gaps = f.slice(1).map((t, i) => t - f[i]);
  const now = whiteboard.renderer.stats || {};
  const draws = {};
  for (const key of Object.keys(now)) draws[key] = now[key] - (window.__stats[key] || 0);
  return { gaps, ticks: window.__ticks, draws };
}"""


def summary(label, data):
    gaps = sorted(data["gaps"])
    ticks = sorted(data["ticks"])

    def pct(xs, q):
        return xs[min(len(xs) - 1, int(len(xs) * q))] if xs else 0

    print(
        f"{label}：帧间隔 中位 {statistics.median(gaps):.1f} ms，95 分位 {pct(gaps, 0.95):.1f} ms，最长 {gaps[-1]:.1f} ms；"
        f"重画 中位 {statistics.median(ticks):.1f} ms，95 分位 {pct(ticks, 0.95):.1f} ms（{len(gaps)} 帧）",
        flush=True,
    )
    if "cost" in data:
        cost = data["cost"]
        print(
            f"  主线程 {cost['TaskDuration']} ms：脚本 {cost['ScriptDuration']}，样式 {cost['RecalcStyleDuration']}，"
            f"排版 {cost['LayoutDuration']}；画了 {data.get('draws')}",
            flush=True,
        )
    return {"median": statistics.median(gaps), "p95": pct(gaps, 0.95), "tick_median": statistics.median(ticks)}


def drag(page, start, delta, frames=60):
    """一根手指拖 ``frames`` 帧（真触摸事件，16 ms 一帧）。"""
    path = [[(start[0] + delta[0] * i / frames, start[1] + delta[1] * i / frames)] for i in range(frames + 1)]
    cdp = page.bench_cdp
    before = metrics(cdp)
    page.evaluate(RECORD)
    touch_frames(page, path)
    page.wait_for_timeout(200)  # 松手后的惯性也算在里面
    data = page.evaluate(STOP)
    after = metrics(cdp)
    data["cost"] = {key: round((after[key] - before[key]) * 1000) for key in COST_KEYS}
    return data


# 浏览器自己报的耗时（秒，累计）：样式、排版、脚本、整个主线程。拖动前后相减就是这次拖动花在哪
COST_KEYS = ("RecalcStyleDuration", "LayoutDuration", "ScriptDuration", "TaskDuration")


def metrics(cdp):
    return {item["name"]: item["value"] for item in cdp.send("Performance.getMetrics")["metrics"]}


def open_page(browser):
    context = browser.new_context(
        viewport={"width": 1180, "height": 820}, device_scale_factor=2, has_touch=True, user_agent=TABLET_UA
    )
    page = context.new_page()
    page.goto(f"http://127.0.0.1:{PORT}/?role=ipad")
    wait_online(page)
    cdp = context.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    cdp.send("Performance.enable")
    page.bench_cdp = cdp
    return page


def bench_board(browser):
    page = open_page(browser)
    count = page.evaluate(SEED, [GLYPH, 30, 50, 48, -200, -200])
    page.wait_for_function(f"() => whiteboard.state.strokes.length >= {count}")
    page.wait_for_timeout(500)
    results = []
    for delta in ((-400, -250), (400, 250), (-400, -250)):
        results.append(summary("大白板 拖动", drag(page, (700, 500), delta)))
    page.context.close()
    return results


def pinch(page, center, start, end, frames=60):
    """两根手指从相距 ``start`` 张开（或捏拢）到 ``end``。"""
    cx, cy = center
    path = []
    for i in range(frames + 1):
        half = (start + (end - start) * i / frames) / 2
        path.append([(cx - half, cy), (cx + half, cy)])
    cdp = page.bench_cdp
    before = metrics(cdp)
    page.evaluate(RECORD)
    touch_frames(page, path)
    page.wait_for_timeout(200)
    data = page.evaluate(STOP)
    after = metrics(cdp)
    data["cost"] = {key: round((after[key] - before[key]) * 1000) for key in COST_KEYS}
    return data


def bench_pinch(browser):
    page = open_page(browser)
    count = page.evaluate(SEED, [GLYPH, 30, 50, 48, -200, -200])
    page.wait_for_function(f"() => whiteboard.state.strokes.length >= {count}")
    page.wait_for_timeout(500)
    results = []
    for start, end in ((200, 500), (500, 200), (200, 500)):
        results.append(summary("大白板 缩放", pinch(page, (590, 410), start, end)))
    page.context.close()
    return results


def bench_doc(browser):
    # 文档在 Mac 窗口里导入（拖进来、选页），iPad 跟着打开同一块板
    mac_context = browser.new_context(viewport={"width": 1200, "height": 800})
    mac = mac_context.new_page()
    mac.goto(f"http://127.0.0.1:{PORT}/?role=mac")
    wait_online(mac)
    before = mac.evaluate("() => whiteboard.state.id")
    mac.evaluate(DROP_FILE, ["讲义.pdf", "application/pdf", pdf_base64(12, (595, 842))])
    mac.click(".import-dialog .lib-btn.primary")
    mac.wait_for_function(
        "(was) => whiteboard.state.id !== was && whiteboard.state.layers.some((l) => l.sheet)",
        arg=before,
        timeout=30000,
    )
    page = open_page(browser)
    page.wait_for_function("() => whiteboard.state.layers.some((l) => l.sheet)", timeout=30000)
    page.evaluate(SEED, [GLYPH, 12, 120, 44, 40, 60])
    page.wait_for_timeout(1500)  # 页面图片从 Mac 那边下载、解码
    results = []
    for delta in ((0, -500), (0, -500), (0, -500)):
        results.append(summary("文档板 翻页", drag(page, (590, 650), delta)))
    page.context.close()
    mac_context.close()
    return results


def main(argv):
    which = argv or ["board", "pinch", "doc"]
    with tempfile.TemporaryDirectory() as data:
        server = subprocess.Popen(
            [sys.executable, "run.py", "--headless", "--port", str(PORT), "--data-dir", data, "--no-mdns"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/boards")
                    break
                except OSError:
                    time.sleep(0.2)
            out = {}
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=chromium_path())
                if "board" in which:
                    out["board"] = bench_board(browser)
                if "pinch" in which:
                    out["pinch"] = bench_pinch(browser)
                if "doc" in which:
                    out["doc"] = bench_doc(browser)
                browser.close()
            print(json.dumps(out, ensure_ascii=False))
        finally:
            server.terminate()
            server.wait(timeout=10)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
