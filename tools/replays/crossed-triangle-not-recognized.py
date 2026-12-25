BUG = "手画的三角形、圆，头尾重叠或者冲过头一截，停住了没有变规整（037 真手画验收）"
FILE = "packages/inksync/inksync/web/shape-fit.js"
OLD = """closedLoop(pts, FIT) || trimmedLoop(pts) || trimmedLoop(pts, HEAD / 2)"""
NEW = """closedLoop(pts, FIT)"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_triangle_whose_ends_cross_becomes_clean"]
