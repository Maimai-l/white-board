BUG = "审校 2026-12-24 第 10 条：贴着页边的字换大号，框不往左挪"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "Math.min(next.p[0], edge - narrowest(next.fs))"
NEW = "next.p[0]"
TESTS = ["tests/e2e/test_text_wrap.py::test_bigger_text_at_the_edge_moves_left_until_two_characters_fit"]
