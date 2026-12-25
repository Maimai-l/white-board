"""笔迹轮廓的标准样例：导出（Python）画的必须和屏幕（JS）一模一样。

屏幕由 ``packages/inksync/inksync/web/stroke.js`` 画，导出由 ``whiteboard/inkpdf.py`` 画——因为导出在
服务端跑，碰不到浏览器。两份实现一旦漂开，导出的 PDF 和屏幕就不是一个形状，而这种偏差只有把 PDF
打开才看得见。

标准只有一份：tests/fixtures/outlines/samples.json。这里拿它测 Python 那边，
tests/js/outline-samples.test.mjs 拿它测 stroke.js，以后的原生实现也对着它测。哪一边改了常数或者
算法，哪一边的测试就红。样例怎么来的、什么时候能改，写在旁边的 make.py 里。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tests.node_here import node_path
from whiteboard import inkpdf

ROOT = Path(__file__).resolve().parents[1]
STROKE_JS = ROOT / "packages" / "inksync" / "inksync" / "web" / "stroke.js"
SAMPLES_FILE = ROOT / "tests" / "fixtures" / "outlines" / "samples.json"
SAMPLES = json.loads(SAMPLES_FILE.read_text(encoding="utf-8"))
CASES = SAMPLES["cases"]

# samples.json 的校验值。只有添了新样例才改它；代码画得不一样了不要改这里，也不要重新生成样例，
# 见 tests/fixtures/outlines/make.py 开头
SAMPLES_SHA256 = "1b2046071090ff641781742a815ba41c59bbba91c82b7fa7dc24e1a53d0a246c"

# 从标准输入读一组笔画，逐条算出形状，结果写到标准输出
OUTLINE_SCRIPT = """
const { strokeOutline, strokeSweep } = await import(process.argv[1]);
let input = "";
for await (const chunk of process.stdin) input += chunk;
const shape = (stroke) => (stroke.tool === "highlighter" ? strokeSweep(stroke) : strokeOutline(stroke));
const out = JSON.parse(input).map((stroke) => shape({ id: "x", color: "#000", ...stroke }));
process.stdout.write(JSON.stringify(out));
"""


def js_outlines(cases):
    node = node_path()
    if node is None:
        pytest.skip("没有 node")
    done = subprocess.run(
        [node, "--input-type=module", "-e", OUTLINE_SCRIPT, STROKE_JS.as_uri()],
        input=json.dumps(
            [{key: case[key] for key in ("tool", "w", "cut", "tip", "p") if key in case} for case in cases]
        ),
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(done.stdout)


def py_outline(case):
    """导出用的那一段代码算出来的形状。"""
    if case["tool"] == "highlighter":
        return inkpdf.sweep(inkpdf.points_of(case), case["w"], case["cut"], case.get("tip", 0))
    return inkpdf.outline_points(inkpdf.points_of(case), case["tool"], case["w"], case["cut"], case.get("tip", 0))


def assert_same_points(got, want, tolerance, what):
    if want and isinstance(want[0][0], (list, tuple)):  # 荧光笔：几层，每层几个多边形
        assert len(got) == len(want), f"{what}：{len(got)} 个，应该是 {len(want)} 个"
        for i, (a, b) in enumerate(zip(got, want)):
            assert_same_points(a, b, tolerance, f"{what} 第 {i} 个")
        return
    assert len(got) == len(want), f"{what}：{len(got)} 个点，应该是 {len(want)} 个"
    for i, (a, b) in enumerate(zip(got, want)):
        assert a == pytest.approx(b, abs=tolerance), f"{what}：第 {i} 个点"


def test_the_samples_are_the_agreed_ones():
    """标准样例没有被人顺手重新生成过。"""
    assert hashlib.sha256(SAMPLES_FILE.read_bytes()).hexdigest() == SAMPLES_SHA256, (
        "samples.json 变了。它是笔迹长什么样的标准，不能为了让测试变绿而重新生成，见 tests/fixtures/outlines/make.py"
    )


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_export_draws_the_sample_outline(case):
    assert_same_points(py_outline(case), case.get("outline") or case["sweep"], SAMPLES["tolerance"], case["name"])


def test_the_export_joins_the_outline_like_the_samples():
    """轮廓点连成路径的方法：二次贝塞尔穿过相邻两点的中点。PDF 里没有二次的，升成三次再比。"""
    cases = [case for case in CASES if "path" in case]
    assert cases
    for case in cases:
        want, cursor = [], None
        for kind, *v in case["path"]:
            if kind == "M":
                want.append(("m", *v))
            elif kind == "Q":
                (x0, y0), (qx, qy, x, y) = cursor, v
                want.append(
                    (
                        "c",
                        x0 + 2 / 3 * (qx - x0),
                        y0 + 2 / 3 * (qy - y0),
                        x + 2 / 3 * (qx - x),
                        y + 2 / 3 * (qy - y),
                        x,
                        y,
                    )
                )
            cursor = v[-2:]
        got = inkpdf.outline_path(inkpdf.points_of(case), case["tool"], case["w"], case["cut"], case.get("tip", 0))
        assert [cmd[0] for cmd in got] == [cmd[0] for cmd in want], case["name"]
        assert_same_points([c[1:] for c in got], [c[1:] for c in want], SAMPLES["tolerance"], case["name"])


def test_the_export_uses_the_opacity_of_the_samples():
    assert inkpdf.ALPHA == {tool: style["alpha"] for tool, style in SAMPLES["tools"].items()}


def test_the_export_and_the_screen_agree_to_the_last_digit():
    """两边直接比，容差比标准样例更小（1e-9）：改了笔迹的算法，第一个要跑的就是这条。"""
    for case, js in zip(CASES, js_outlines(CASES)):
        assert_same_points(py_outline(case), js, 1e-9, case["name"])
