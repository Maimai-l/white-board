BUG = "手画的三角形、圆，头尾重叠或者冲过头一截，停住了没有变规整（037 真手画验收）"
FILE = "packages/inksync/inksync/web/shape-fit.js"
OLD = """closedLoop(pts, FIT) || closedLoop(trimmed(pts), TRIMMED_FIT) || closedLoop(trimmed(pts, HEAD / 2), TRIMMED_FIT)"""
NEW = """closedLoop(pts, FIT)"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_triangle_whose_ends_cross_becomes_clean"]
