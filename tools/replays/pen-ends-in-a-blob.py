BUG = "起笔、收笔是圆疙瘩，没有笔锋（043，用户 2026-12-25：「奇丑无比」）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  if (start || end) smooth = taper(smooth, w, start, end, cut === 0);\n"
NEW = ""
TESTS = ["tests/e2e/test_pen_look.py::test_a_stroke_ends_in_a_point_after_the_pen_lifts"]
