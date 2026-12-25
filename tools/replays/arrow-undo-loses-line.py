BUG = "合成箭头以后撤销一次，要退回直线和手画的头，不能把线弄没（037）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """removed: [...replaced, ...handPlain]"""
NEW = """removed: handPlain"""
TESTS = ["tests/e2e/test_shape_kinds.py::test_a_vee_at_the_end_of_a_line_makes_an_arrow"]
