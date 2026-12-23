BUG = "整笔橡皮碰到文字框会把字删掉（审校 029 第 7 项）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  if (isText(stroke)) return false; // 橡皮不擦文字框：删字用文字框自己的删除"
NEW = "  if (isText(stroke)) return true;"
TESTS = ["tests/e2e/test_text_on_screen.py::test_the_eraser_takes_the_ink_and_leaves_the_text"]
