BUG = "很短的一笔擦掉一头，剩下那头忽然变尖（043 审查时发现）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  if (full >= 0.5) return;\n"
NEW = "  if (full >= 0) return;\n"
TESTS = ["tests/e2e/test_pen_look.py::test_rubbing_out_one_end_of_a_short_stroke_leaves_the_other_end"]
