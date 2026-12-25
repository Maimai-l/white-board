BUG = "荧光笔画的矩形、箭头，接头和转角会叠深（037 的要求）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = """one ? [pts] : foldRuns("""
NEW = """false ? [pts] : foldRuns("""
TESTS = ["tests/e2e/test_shape_kinds.py::test_a_shape_has_one_even_width_and_clean_corners"]
