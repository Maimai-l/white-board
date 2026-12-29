BUG = "屏幕上的文字永远不加粗（审校 9）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = "      ctx.font = fontFor(MEASURE_SIZE, run.bold);\n      ctx.fillText(piece, x, 0);"
NEW = "      ctx.font = fontFor(MEASURE_SIZE, false);\n      ctx.fillText(piece, x, 0);"
TESTS = ["tests/e2e/test_sync_on_screen.py::test_bold_text_is_drawn_heavier_on_both_screens"]
