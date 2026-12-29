BUG = "抬笔时力度下降也算进粗细，收笔裂开一道白缝、鼓个球（039，用户 2026-12-29：「这个收笔出现恶心的缺口」）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "    if (raw < held) {\n"
NEW = "    if (raw < 0) {\n"
TESTS = ["tests/e2e/test_brushes.py::test_lifting_the_pen_keeps_the_width"]
