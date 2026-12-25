BUG = "「你看看那些对钩，笔迹生成能丑陋到这样是一种本事」：iPad 网页一帧一个点，写快了是一段段直线（043，用户 2026-12-25）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "const SPARSE_STEPS = 100;\n"
NEW = "const SPARSE_STEPS = 1;\n"
TESTS = ["tests/e2e/test_sparse_ink.py::test_a_round_stroke_stays_round"]
