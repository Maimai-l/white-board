BUG = "一笔写的 x、划掉用的叉停住以后变成三角形（037，公开的真人笔画量出来的：一半的 x 会变）"
FILE = "packages/inksync/inksync/web/shape-fit.js"
OLD = """const OVERSHOOT = { short: 0.2, long: 0.4 };"""
NEW = """const OVERSHOOT = { short: 9, long: 9 };"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_an_x_written_in_one_stroke_stays_as_written"]
