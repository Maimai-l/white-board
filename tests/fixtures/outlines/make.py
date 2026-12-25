"""往标准样例 samples.json 里添笔画。

samples.json 是笔迹轮廓唯一的标准：屏幕（stroke.js）、导出（whiteboard/inkpdf.py）和以后的原生实现
都对着它测。里面的轮廓是屏幕那边算出来的，2026-12-23 定下；2026-12-24 用户要笔迹向苹果的看齐
（docs/backlog/039-sharp-turns.md），笔刷重做，全部换过一遍；2026-12-25 用户说笔迹还是难看
（docs/backlog/043-pen-look.md），路径换成平滑曲线，钢笔有了轻重和笔锋，手写的样例又换过一遍
（形状识别画出来的那几条没变），采样稀的一笔有了自己的画法。

``samples.json``：``tolerance`` 是每个坐标最多差多少（白板单位）；``tools`` 是各种笔的不透明度；
``cases`` 一行一条：

* ``tool``、``w``、``cut``、``p``，有的还有 ``tip``：输入，和白板文件里存的笔画一样（``p`` 是压平的
  x、y、压感；``cut`` 的第 0、1 位是起笔、收笔画成平口；``tip`` 的第 0、1 位是起笔、收笔收尖，第 2 位是
  新的粗细曲线，第 3 位是采样稀）。没有 ``tip`` 的由代码自己认，见 docs/format.zh-CN.md 的「笔画轮廓」；
* ``outline``：钢笔和马克笔期望的轮廓点列。点数必须一样，每个坐标差不超过 ``tolerance``；
* ``sweep``：荧光笔期望的形状，几层、每层几个凸多边形。每层按 nonzero 填一次，层与层叠起来颜色加深；
* ``path``（只有几条有）：轮廓点怎样连成闭合路径，``M`` 起点、``Q`` 控制点和终点、``Z`` 闭合，按 nonzero 填充。

**测试红了不要来这里重新生成。** 红了说明有一边画出来的笔迹变了：已经写好的白板打开会变样，或者导出和
屏幕对不上。要改回去的是代码。所以这个脚本只添新的样例：已有的样例和代码现在算出来的不一样时，它报错，
什么都不写。

添一条：在 ``cases()`` 里加，跑 ``python tests/fixtures/outlines/make.py``（要有 node），再把它打印的
校验值写进 tests/test_outline_parity.py 的 ``SAMPLES_SHA256``。

真的决定要改笔迹的样子（用户同意，改之前写的字也会跟着变）：自己动手从 samples.json 里删掉受影响的样例
再跑，并且在提交说明里写清楚改了什么、为什么。
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from tests.fixtures.recorded_strokes import REAL_FAST_STROKE, REAL_HOOK_STROKE  # noqa: E402

SAMPLES = HERE / "samples.json"
STROKE_JS = ROOT / "packages" / "inksync" / "inksync" / "web" / "stroke.js"
TOLERANCE = 1e-6
DIGITS = 8  # 轮廓存几位小数：比容差细两位

SCRIPT = """
const { TOOLS, strokeOutline, strokePaths, strokeSweep } = await import(process.argv[1]);
globalThis.Path2D = class {
  cmds = [];
  moveTo(...v) { this.cmds.push(["M", ...v]); }
  quadraticCurveTo(...v) { this.cmds.push(["Q", ...v]); }
  closePath() { this.cmds.push(["Z"]); }
};
let input = "";
for await (const chunk of process.stdin) input += chunk;
const outlines = JSON.parse(input).map((s) => {
  const stroke = { id: "x", color: "#000000", ...s };
  if (s.tool === "highlighter") return { sweep: strokeSweep(stroke) };
  return { outline: strokeOutline(stroke), path: strokePaths(stroke)[0].cmds };
});
const tools = Object.fromEntries(Object.entries(TOOLS).map(([k, v]) => [k, { alpha: v.alpha }]));
process.stdout.write(JSON.stringify({ outlines, tools }));
"""


def flat(points):
    return [round(v, 4) for point in points for v in point]


def cases():
    """``(名字, 笔, 线宽, 切口, 点列, 要不要连路径一起存[, tip])``。点列是压平的 x、y、压感。"""
    wave = [(4 * i, 30 * math.sin(i / 4) + 3 * math.sin(i * 1.7), 0.02 + 0.1 * (i / 40)) for i in range(41)]
    sweep = [(5 * i, 8 * math.sin(i / 3), i / 40) for i in range(41)]
    out_of_range = [(6 * i, 2 * i, [-0.5, 0, 0.4, 1, 1.7][i % 5]) for i in range(20)]
    for tool, width in (("pen", 0.4), ("pen", 3), ("pen", 13), ("marker", 7.8), ("highlighter", 18)):
        yield f"{tool}-{width:g}-wave", tool, width, 0, wave, False
    yield "pen-pressure-0-to-1", "pen", 9, 0, sweep, False
    yield "marker-ignores-pressure", "marker", 9, 0, sweep, False
    yield "pen-pressure-out-of-range", "pen", 9, 0, out_of_range, False
    # 点很少
    yield "dot-pen-light", "pen", 9, 0, [(5, 5, 0.03)], True
    yield "dot-pen-full", "pen", 9, 0, [(5, 5, 1)], False
    yield "dot-marker", "marker", 26, 0, [(-3.25, 7.5, 0.5)], False
    yield "two-points", "pen", 5, 0, [(0, 0, 0.1), (30, 12, 0.3)], True
    yield "two-points-under-a-unit", "pen", 5, 0, [(0, 0, 0.1), (0.3, 0.2, 0.3)], False
    yield "three-points", "pen", 5, 0, [(0, 0, 0.1), (20, 3, 0.2), (31, 24, 0.05)], False
    # 重复的点：按住不动、整笔都在一个地方
    held = wave[:12] + [wave[12]] * 9 + wave[12:24] + [wave[24]] * 2 + wave[24:]
    yield "held-still-in-the-middle", "pen", 6, 0, held, False
    yield "held-still-at-both-ends", "pen", 6, 0, [wave[0]] * 6 + wave + [wave[-1]] * 6, False
    yield "all-points-the-same", "marker", 6, 0, [(8, 9, 0.2)] * 7, False
    # 急转弯：原路折返、尖角、比笔还小的圈、来回涂
    back = [(3 * i, 0.4 * i, 0.08) for i in range(20)] + [(57 - 3 * i, 7.6 + 0.9 * i, 0.08) for i in range(1, 20)]
    yield "turn-back", "pen", 8, 0, back, False
    corners = [(0, 0), (40, 7), (5, 21), (52, 33), (49, -20), (-12, 15)]
    spiky = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        spiky += [(ax + (bx - ax) * t / 6, ay + (by - ay) * t / 6, 0.05 + t / 60) for t in range(6)]
    yield "sharp-corners", "pen", 6, 0, spiky, False
    loop = [(2.6 * math.cos(i / 2.3), 2.1 * math.sin(i / 2.3), 0.06) for i in range(30)]
    yield "loop-smaller-than-the-nib", "marker", 14, 0, loop, False
    # 收笔前慢下来，点越来越密
    slow = [(1.5 * i, 0.5 * i, 0.06) for i in range(8)]
    slow += [(10.5 + 0.11 * i, 3.5 + 0.11 * i / 3, 0.06) for i in range(1, 13)]
    yield "slows-down-at-the-end", "pen", 0.8, 0, slow, False
    # 点一下就抬起：起点粗、终点极细，两个点挨得很近
    yield "tap", "pen", 13, 0, [(0, 0, 0.09), (0.6, 0.9, 0.0)], False
    # 点一个点：两头轻、中间重，整笔走不到一个单位多一点
    yield "dot-heaviest-in-the-middle", "pen", 13, 0, [(0, 0, 0.004), (0.4, 0.3, 0.12), (1.2, 0.9, 0.01)], False
    yield "highlighter-dot", "highlighter", 30, 0, [(7, 7, 0.5)], False
    yield "highlighter-line", "highlighter", 30, 0, [(i * 9, 3 * math.sin(i), 0.5) for i in range(12)], False
    back_and_forth = [(i * 8, i * i / 90, 0.5) for i in range(20)] + [(152 - i * 8, 5 + i / 4, 0.5) for i in range(20)]
    yield "highlighter-back-and-forth", "highlighter", 30, 0, back_and_forth, False
    yield "highlighter-cut-both", "highlighter", 30, 3, wave, False
    yield "scribble", "highlighter", 18, 0, [(i * 1.3 + 25 * math.sin(i), i * 0.4, 0.5) for i in range(60)], False
    # 形状识别画出来的图形：力度处处一样，转角连着三个一样的点，荧光笔只涂一层；封闭图形的每个点
    # 都放两个（twice），荧光笔用圆笔尖
    def outline(corners, step=12, twice=False):
        points = [corners[0]]
        for i, ((ax, ay), (bx, by)) in enumerate(zip(corners, corners[1:]), 2):
            n = max(1, math.ceil(math.hypot(bx - ax, by - ay) / step))
            points += [(ax + (bx - ax) * k / n, ay + (by - ay) * k / n) for k in range(1, n) for _ in range(2 if twice else 1)]
            points += [(bx, by)] * (3 if i < len(corners) else 1)
        return [(x, y, 0.3) for x, y in points]

    square = [(0, 0), (159.2, 16), (150.2, 105.6), (-9, 89.6), (0, 0)]  # 斜一点，正的会卡在共线的判断上
    arrow = outline([(0, 0), (200, 30), (163, 5), (200, 30), (156, 44)])
    ring = [(90 * math.cos(i / 6 + 0.1), 50 * math.sin(i / 6 + 0.1)) for i in range(37)]
    yield "drawn-rectangle-pen", "pen", 13, 0, outline(square), False
    yield "drawn-arrow-marker", "marker", 13, 0, arrow, False
    yield "drawn-arrow-highlighter", "highlighter", 30, 0, arrow, False
    yield "drawn-rectangle-highlighter", "highlighter", 30, 0, outline(square, twice=True), False
    yield "drawn-ellipse-highlighter", "highlighter", 30, 0, outline([*ring, ring[0]], twice=True), False
    # 擦掉一截以后剩下的那段：还是一层、一样粗
    yield "drawn-rectangle-highlighter-cut", "highlighter", 30, 3, outline(square, twice=True)[9:-12], False
    # 像素橡皮切出来的平口
    yield "cut-start", "pen", 16, 1, wave[:20], False
    yield "cut-end", "pen", 16, 2, wave[:20], False
    yield "cut-both", "marker", 16, 3, wave[:20], False
    # 很长的一笔；坐标很大（大白板的边上）
    rng = random.Random(34)
    long, x, y, turn = [], 0.0, 0.0, 0.0
    for i in range(1500):
        turn += rng.uniform(-0.35, 0.35)
        x += 2.4 * math.cos(turn)
        y += 2.4 * math.sin(turn)
        long.append((x, y, 0.05 + 0.04 * math.sin(i / 30)))
    yield "long-1500-points", "pen", 5, 0, long, False
    yield "far-from-the-origin", "pen", 5, 0, [(x + 81234.5, y - 45678.25, p) for x, y, p in wave], False
    # 新写的钢笔（带 tip）：两头收尖、只收一头、都不收
    full = [(4 * i, 30 * math.sin(i / 4) + 3 * math.sin(i * 1.7), 0.35 + 0.2 * math.sin(i / 3)) for i in range(41)]
    for tip in (7, 6, 5, 4):
        yield f"tip-{tip}", "pen", 5, 0, full, tip == 7, tip
    yield "tip-thin", "pen", 0.8, 0, full, False, 7
    yield "tip-thick", "pen", 26, 0, full, False, 7
    yield "tip-pressure-out-of-range", "pen", 9, 0, out_of_range, False, 7
    yield "tip-sharp-corners", "pen", 6, 0, [(x, y, 6 * p) for x, y, p in spiky], False, 7
    yield "tip-turn-back", "pen", 8, 0, [(x, y, 0.35) for x, y, _ in back], False, 7
    yield "tip-fast", "pen", 5, 0, [(37 * i, 9 * i - i * i, 0.4 - 0.03 * i) for i in range(9)], False, 7
    yield "tip-dot", "pen", 13, 0, [(5, 5, 0.03)], True, 7
    yield "tip-tap", "pen", 13, 0, [(0, 0, 0.2), (0.6, 0.9, 0.0)], False, 7
    yield "tip-comma", "pen", 6, 0, [(0, 0, 0.2), (1.1, 1.4, 0.36), (0.6, 3.9, 0.3), (-1.3, 6.2, 0.1)], False, 7
    yield "tip-held-at-both-ends", "pen", 6, 0, [full[0]] * 6 + full + [full[-1]] * 6, False, 7
    # 橡皮擦掉一头以后剩下的：断口是平的、不收尖，另一头照旧
    yield "tip-cut-start", "pen", 8, 1, full[9:], False, 6
    yield "tip-cut-end", "pen", 8, 2, full[:30], False, 5
    yield "tip-cut-both", "pen", 8, 3, full[9:30], False, 4
    # 采样稀的（tip 带 8）：对钩、写到一半折返、两头带小钩、点有重复的、橡皮擦过的、只有两三个点的
    tick = [(0, 0, 0.1), (1.5, 9, 0.12), (5, 23, 0.15), (13, 34, 0.18), (29, 36, 0.24), (58, 21, 0.35)]
    tick += [(97, -3, 0.45), (139, -27, 0.52), (158, -37, 0.5), (183, -59, 0.3)]
    yield "sparse-tick", "pen", 3, 0, tick, True, 15
    yield "sparse-tick-marker", "marker", 7.8, 0, tick, False, 12
    yield "sparse-tick-highlighter", "highlighter", 18, 0, tick, False, 12
    turned = [*tick[:7], (62, 19, 0.4), (31, 29, 0.3), (12, 47, 0.2), (17, 71, 0.2), (40, 76, 0.1)]
    yield "sparse-turn-back", "pen", 3, 0, turned, False, 15
    hooks = [(1.1, 0.9, 0.1), (0.2, -0.3, 0.12), *((x, y + 4, p) for x, y, p in tick), (182.4, -54.3, 0.1)]
    yield "sparse-hooks", "pen", 4, 0, hooks, False, 15
    yield "sparse-held", "pen", 4, 0, [tick[0]] * 3 + tick[:4] + [tick[4]] * 3 + tick[5:] + [tick[-1]] * 2, False, 15
    yield "sparse-cut-both", "pen", 6, 3, hooks, False, 12
    yield "sparse-two-points", "pen", 5, 0, [(0, 0, 0.1), (30, 12, 0.3)], False, 15
    yield "sparse-three-points", "pen", 5, 0, [(0, 0, 0.1), (20, 3, 0.2), (31, 24, 0.05)], False, 15
    # 没有 tip 的：Apple Pencil 写的按新的样子画，点稀不稀看点距；鼠标和手指写的（开头是 1）、断过开头的照旧
    near = [(x / 4, y / 4, p) for x, y, p in full]
    yield "unmarked-dense", "pen", 3, 0, near, False
    yield "dense-highlighter", "highlighter", 18, 0, full, False, 4
    yield "unmarked-web", "pen", 3, 0, tick, False
    yield "unmarked-web-marker", "marker", 7.8, 0, tick, False
    yield "unmarked-shell", "pen", 5, 0, full, False
    yield "unmarked-mouse", "pen", 5, 0, [(x, y, 1 if i == 0 else p) for i, (x, y, p) in enumerate(full)], False
    yield "unmarked-cut-start", "pen", 5, 1, full, False
    # 真机录的
    yield "recorded-fast", "pen", 13, 0, REAL_FAST_STROKE, False
    yield "recorded-hook", "pen", 13, 0, REAL_HOOK_STROKE, False


def from_screen(strokes):
    """屏幕那边（stroke.js）算出来的轮廓、路径，和各种笔的透明度。"""
    done = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, STROKE_JS.as_uri()],
        input=json.dumps(strokes),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def far(a, b):
    """两组（可以一层套一层的）坐标差多少；个数不一样就是无穷大。"""
    if isinstance(a, (int, float)):
        return abs(a - b)
    if len(a) != len(b):
        return math.inf
    return max((far(u, v) for u, v in zip(a, b)), default=0.0)


def nudge(points):
    """每个点挪动不到 1e-9；重复的点挪得一样，仍然是重复的点。"""
    rng = random.Random(1)
    moves = {}
    out = []
    for i in range(0, len(points), 3):
        x, y, pressure = points[i : i + 3]
        dx, dy = moves.setdefault((x, y), (rng.uniform(-1e-9, 1e-9), rng.uniform(-1e-9, 1e-9)))
        out += [x + dx, y + dy, pressure]
    return out


def rounded(value):
    if isinstance(value, list):
        return [rounded(v) for v in value]
    return round(value, DIGITS) if isinstance(value, (int, float)) else value


def main() -> int:
    kept = json.loads(SAMPLES.read_text(encoding="utf-8")) if SAMPLES.exists() else {"cases": []}
    old = {case["name"]: case for case in kept["cases"]}
    wanted = list(cases())
    inputs = [
        {"tool": t, "w": w, "cut": cut, **({"tip": tip[0]} if tip else {}), "p": flat(pts)}
        for _, t, w, cut, pts, _, *tip in wanted
    ]
    result = from_screen(inputs)
    if kept.get("tools", result["tools"]) != result["tools"]:
        print("各种笔的透明度和标准样例里的不一样：改回代码，不要改样例", file=sys.stderr)
        return 1

    # 输入挪动一点点（1e-9），轮廓也只能动一点点。不然这条样例正好卡在算法的某个判断上，
    # 换一种语言、换一个数学库就会差出几个点，不能当标准
    nudged = [dict(s, p=nudge(s["p"])) for s in inputs]
    for (name, *_), a, b in zip(wanted, result["outlines"], from_screen(nudged)["outlines"]):
        kind = "sweep" if "sweep" in a else "outline"
        if name not in old and far(a[kind], b[kind]) > TOLERANCE / 2:
            print(f"{name}：输入差 1e-9 轮廓就变了，换一条", file=sys.stderr)
            return 1

    changed, added = [], []
    for (name, _, _, _, _, with_path, *_), stroke, made in zip(wanted, inputs, result["outlines"]):
        kind = "sweep" if "sweep" in made else "outline"
        case = {"name": name, **stroke, kind: rounded(made[kind])}
        if with_path:
            case["path"] = rounded(made["path"])
        if name not in old:
            added.append(case)
        elif any(old[name].get(k) != case.get(k) for k in ("tool", "w", "cut", "tip", "p")):
            changed.append(f"{name}（输入）")
        elif far(old[name].get(kind, []), made[kind]) > TOLERANCE:
            changed.append(name)
    if changed:
        print("这些样例和代码现在算出来的不一样，什么都没写：" + "、".join(changed), file=sys.stderr)
        return 1

    body = [json.dumps(case, ensure_ascii=False, separators=(",", ":")) for case in [*kept["cases"], *added]]
    head = f'{{"tolerance":{TOLERANCE},"tools":{json.dumps(result["tools"])},"cases":[\n'
    SAMPLES.write_text(head + ",\n".join(body) + "\n]}\n", encoding="utf-8")
    print(f"添了 {len(added)} 条，一共 {len(body)} 条")
    print("SAMPLES_SHA256 =", hashlib.sha256(SAMPLES.read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
