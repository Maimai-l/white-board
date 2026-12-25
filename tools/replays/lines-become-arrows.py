BUG = "用直线一条条拼平行四边形，边变成了箭头（037 审查）"
FILE = "packages/inksync/inksync/web/input-shape.js"
OLD = """if (!arrow.half) return take(arrow, one);"""
NEW = """if (!arrow.half || (held && one === a)) return take(arrow, one);"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_parallelogram_drawn_side_by_side_stays_four_lines"]
