BUG = "写字时每一笔末尾停一下，字母和数字变成圆（037：变错比没变糟）"
FILE = "packages/inksync/inksync/web/shape-fit.js"
OLD = """export const CLOSED_MIN_PX = 56;"""
NEW = """export const CLOSED_MIN_PX = 16;"""
TESTS = ["tests/e2e/test_shape_kinds.py::test_a_page_of_writing_stays_as_written"]
