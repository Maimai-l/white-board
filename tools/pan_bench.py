"""量 iPad 上拖动、翻页卡不卡：拖动过程中每一帧花多久。

在 Chromium 里开一个 iPad 大小（1180×820、两倍像素）的触摸页面，CPU 放慢 4 倍（接近 iPad 上 Safari
画这么大一块画布的速度），然后：

- 大白板：铺满约 1500 笔手写，一根手指拖着平移；
- 文档板：导入一份有文字、照片和曲线图的 15 页 PDF（tests/fixtures/paper_pdf.py 自己生成的，不是空白页），
  每页写几笔，然后按人读 PDF 的样子翻：顺着往下读、连着快翻、马上翻回头、拖滑条跳到后面。

打印拖动期间相邻两帧的间隔（中位数、95 分位、最长）和每帧画布重画花的时间；文档板另外记取图次数、
视野还在动时整屏重画了几次、一共画了几屏像素、屏幕上有页却没有图的时间、停下到页图清楚的时间。
数字只用来前后对比，不当绝对值：真机上的快慢以发版检查表里的真机为准。

用法::

    python tools/pan_bench.py                    # 都量一遍
    python tools/pan_bench.py board              # 只量大白板
    python tools/pan_bench.py doc --runs 5       # 文档板量 5 次取中位数（每次一块新白板、一个新页面）
    python tools/pan_bench.py doc --engine webkit --runs 5   # WebKit：没有 CPU 降速，手势用合成事件
"""

from __future__ import annotations

import argparse
import json
import re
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

from e2e.support import TABLET_UA, chromium_path, fire, touch_frames, wait_online  # noqa: E402
from fixtures.paper_pdf import paper_pdf  # noqa: E402
from fixtures.recorded_strokes import REAL_FAST_STROKE  # noqa: E402

PORT = 8975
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
    page.bench_cdp = None
    if browser.browser_type.name == "chromium":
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


# 文档板：记下每一帧视野动没动、屏幕上的页有没有图。画没画上看底层画布真的收到了哪几页的图
# （包住 drawImage），不看应用自己的记录，这样改前改后的代码量法一样。
DOC_RECORD = """() => {
  const r = whiteboard.renderer;
  const w = (window.__doc = { frames: [], moving: [], blank: [], sharp: [], full: 0, area: 0, tick: 0, held: 0 });
  w.still = 0;
  if (!r.__docWrapped) {
    r.__docWrapped = true;
    window.__drawn = new Map(); // 页 -> 画布上那张图的宽度
    const ctx = r.baseCtx;
    const draw = ctx.drawImage.bind(ctx);
    ctx.drawImage = (img, ...rest) => {
      const found = /\\/api\\/doc\\/[^/]+\\/(\\d+)\\?w=(\\d+)/.exec(img.currentSrc || img.src || '');
      if (found) window.__drawn.set(+found[1], +found[2]);
      return draw(img, ...rest);
    };
    // 渲染器一帧自己占了主线程多久：图没解码好就画的话，解码也算在里面
    const tick = r.tick.bind(r);
    r.tick = () => {
      const t = performance.now();
      tick();
      const d = window.__doc;
      const took = performance.now() - t;
      if (d.isMoving) { d.tick = Math.max(d.tick, took); d.held += took; }
    };
    // 画了多大一块：整屏算 1，补边、补页按面积算
    const full = r.fullRedraw.bind(r);
    r.fullRedraw = () => { const d = window.__doc; d.area += 1; if (d.isMoving) d.full += 1; full(); };
    const part = r.redrawScreen.bind(r);
    r.redrawScreen = (x0, y0, x1, y1) => {
      window.__doc.area += ((x1 - x0) * (y1 - y0)) / (r.viewW * r.viewH);
      part(x0, y0, x1, y1);
    };
  }
  let last = null;
  const loop = (t) => {
    if (window.__doc !== w || w.stop) return;
    const v = whiteboard.viewport;
    const key = [v.x, v.y, v.scale].join();
    if (key !== last) w.movedAt = t;
    last = key;
    // 手还没停：正按着，或者松手后还在滑（最后一次动之后 60 ms 以内）
    w.isMoving = t - w.movedAt < 60;
    const view = v.visibleRect(r.viewW, r.viewH);
    let blank = false;
    let sharp = true;
    whiteboard.state.layers.forEach((layer, i) => {
      if (!layer.src) return;
      const seen = layer.y * 1 < view.y1 && layer.y + layer.height > view.y0;
      if (!seen) { window.__drawn.delete(i); return; }
      const width = window.__drawn.get(i) || 0;
      if (!width) blank = true;
      if (width < Math.min(2400, layer.width * v.scale * r.dpr)) sharp = false;
    });
    w.frames.push(t);
    w.moving.push(w.isMoving);
    w.blank.push(blank);
    w.sharp.push(sharp);
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}"""

# 视野停住 150 ms 以上、屏幕上每一页都是清楚的
DOC_SHARP = "() => { const w = window.__doc; const n = w.sharp.length; return n > 0 && w.sharp[n - 1] && w.frames[n - 1] - w.movedAt > 150; }"

DOC_STOP = """() => {
  const w = window.__doc;
  w.stop = true;
  let blank = 0;
  let sharpAt = w.frames.length - 1;
  while (sharpAt > 0 && w.sharp[sharpAt - 1]) sharpAt -= 1;
  const gaps = [];
  for (let i = 1; i < w.frames.length; i++) {
    const gap = w.frames[i] - w.frames[i - 1];
    if (w.blank[i]) blank += gap;
    if (w.moving[i]) gaps.push(gap);
  }
  return { gaps, blank, full: w.full, area: w.area, tick: w.tick, held: w.held, wait: Math.max(0, w.frames[sharpAt] - w.movedAt) };
}"""


def swipe(page, start, delta, frames):
    """一根手指划一下：``frames`` 帧划过 ``delta``，松手时带着惯性。"""
    path = [[(start[0], start[1] + delta * i / frames)] for i in range(frames + 1)]
    if page.bench_cdp:
        touch_frames(page, path)
        return
    fire(page, "down", *path[0][0], "touch", 31, 0.5)
    for ((x, y),) in path[1:]:
        page.wait_for_timeout(16)
        fire(page, "move", x, y, "touch", 31, 0.5)
    fire(page, "up", *path[-1][0], "touch", 31, 0)


def read_on(page):
    """顺着往下读：一次划大半屏，停下来看一眼再划。"""
    for _ in range(8):
        swipe(page, (590, 700), -520, 14)
        page.wait_for_timeout(700)


def flip_on(page):
    """连着快翻：手指很快地划 7 下，中间几乎不停。"""
    for _ in range(7):
        swipe(page, (590, 700), -500, 6)
        page.wait_for_timeout(80)


def flip_back(page):
    """马上翻回头。"""
    for _ in range(7):
        swipe(page, (590, 200), 500, 6)
        page.wait_for_timeout(80)


def jump(page):
    """按住页码滑条拖到八成的地方。"""
    swipe(page, (590, 500), -60, 4)
    page.wait_for_function("() => document.querySelector('.scrubber').dataset.state !== 'hidden'")
    thumb = page.locator(".scrubber-hit").bounding_box()
    track = page.locator(".scrubber").bounding_box()
    x, y = thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2
    frames = 20
    path = [(x, y + (track["y"] + track["height"] * 0.8 - y) * i / frames) for i in range(frames + 1)]
    if page.bench_cdp:
        touch_frames(page, [[point] for point in path])
        return
    page.mouse.move(*path[0])
    page.mouse.down()
    for point in path[1:]:
        page.wait_for_timeout(16)
        page.mouse.move(*point)
    page.mouse.up()


DOC_SCENES = (("顺着读", read_on), ("快翻", flip_on), ("翻回头", flip_back), ("拖滑条跳转", jump))


def bench_doc(browser, pages=15):
    """一次完整的翻阅：新白板、新页面，四个场景接着做（翻回头接在快翻后面，才量得出刚看过的还在不在）。"""
    body = paper_pdf(pages)
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/doc?name=paper.pdf", data=body, method="POST")
    urllib.request.urlopen(request).read()
    page = open_page(browser)
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/api/doc/" in r.url else None)
    page.wait_for_function("(n) => whiteboard.state.layers.filter((l) => l.sheet).length === n", arg=pages)
    page.evaluate(SEED, [GLYPH, 12, 60, 44, 40, 60])
    page.evaluate(DOC_RECORD)
    page.evaluate("() => whiteboard.renderer.requestFull()")
    page.wait_for_function(DOC_SHARP, timeout=20000)
    page.wait_for_timeout(1500)  # 打开之后看了一会儿第一页
    out = {}
    seen = set()
    for label, act in DOC_SCENES:
        requests.clear()
        page.evaluate(DOC_RECORD)
        before = metrics(page.bench_cdp) if page.bench_cdp else None
        act(page)
        page.wait_for_function(DOC_SHARP, timeout=20000)
        data = page.evaluate(DOC_STOP)
        gaps = sorted(data["gaps"])
        found = [re.search(r"/(\d+)\?w=(\d+)", url).groups() for url in requests if "?w=" in url]
        wide = [item for item in found if int(item[1]) > 1024]
        out[label] = {
            "取图": len(found),
            "清楚的图": len(wide),
            "重复取": len([item for item in found if item in seen]) + len(found) - len(set(found)),
            "动着时整屏重画": data["full"],
            "画了几屏": round(data["area"], 1),
            "渲染最长ms": round(data["tick"], 1),
            "渲染合计ms": round(data["held"], 1),
            "帧中位": round(statistics.median(gaps), 1),
            "帧95": round(gaps[min(len(gaps) - 1, int(len(gaps) * 0.95))], 1),
            "最长帧": round(gaps[-1], 1),
            "超过50ms": sum(1 for gap in gaps if gap > 50),
            "超过100ms": sum(1 for gap in gaps if gap > 100),
            "没有图ms": round(data["blank"]),
            "停下到清楚ms": round(data["wait"]),
        }
        seen.update(found)
        if before:
            out[label]["主线程ms"] = round((metrics(page.bench_cdp)["TaskDuration"] - before["TaskDuration"]) * 1000)
        page.wait_for_timeout(600)
    page.context.close()
    return out


def doc_summary(runs):
    """几次运行每一项取中位数，后面括号里是最小和最大。"""
    out = {}
    for label, _ in DOC_SCENES:
        print(f"文档板 {label}（{len(runs)} 次的中位数，括号里是最小–最大）", flush=True)
        out[label] = {}
        for key in runs[0][label]:
            values = [run[label][key] for run in runs]
            out[label][key] = statistics.median(values)
            print(f"  {key}：{statistics.median(values):g}（{min(values):g}–{max(values):g}）", flush=True)
    return out


def main(argv):
    parser = argparse.ArgumentParser(description="量拖动、缩放、翻页卡不卡")
    parser.add_argument("which", nargs="*", help="board、pinch、doc，不写就都量")
    parser.add_argument("--runs", type=int, default=1, help="文档板量几次取中位数")
    parser.add_argument("--pages", type=int, default=15, help="文档板的 PDF 有几页")
    parser.add_argument("--engine", default="chromium", choices=["chromium", "webkit"])
    args = parser.parse_args(argv)
    which = args.which or (["board", "pinch", "doc"] if args.engine == "chromium" else ["doc"])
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
                if args.engine == "chromium":
                    browser = pw.chromium.launch(executable_path=chromium_path())
                else:
                    browser = pw.webkit.launch()
                if "board" in which:
                    out["board"] = bench_board(browser)
                if "pinch" in which:
                    out["pinch"] = bench_pinch(browser)
                if "doc" in which:
                    out["doc"] = doc_summary([bench_doc(browser, args.pages) for _ in range(args.runs)])
                browser.close()
            print(json.dumps(out, ensure_ascii=False))
        finally:
            server.terminate()
            server.wait(timeout=10)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
