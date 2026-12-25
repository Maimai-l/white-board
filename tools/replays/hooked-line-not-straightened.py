BUG = "Pencil 画的直线，起笔往回带了一小钩，停住了没有变直（037 真手画验收）"
FILE = "packages/inksync/inksync/web/shape-fit.js"
OLD = """const bare = withoutHooks(path);"""
NEW = """const bare = path;"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_line_whose_pen_hooked_back_at_the_start_becomes_straight"]
