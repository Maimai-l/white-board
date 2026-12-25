BUG = "「你看看那些对钩，笔迹生成能丑陋到这样是一种本事」：iPad 网页一帧一个点，点和点之间连成直线（用户 2026-12-25）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  const points = getStrokePoints(input, {\n"
NEW = """  const between = (a, b, k) => a.map((v, j) => v + ((b[j] - v) * k) / 40);
  const straight = input.flatMap((b, i) => (i ? Array.from({ length: 40 }, (_, k) => between(input[i - 1], b, k + 1)) : [b]));
  const points = getStrokePoints(straight, {
"""
TESTS = [
    "tests/e2e/test_sparse_ink.py::test_a_round_stroke_stays_round",
    "tests/e2e/test_sparse_ink.py::test_a_tick_is_round_at_the_bottom",
]
