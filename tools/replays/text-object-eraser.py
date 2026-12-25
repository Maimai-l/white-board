BUG = "整笔橡皮碰到文字框会把字删掉（审校 029 第 7 项）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  return !!erase && erase(stroke, x, y, radius);"
NEW = "  return !erase || erase(stroke, x, y, radius);"
TESTS = ["tests/e2e/test_text_on_screen.py::test_the_eraser_takes_the_ink_and_leaves_the_text"]
