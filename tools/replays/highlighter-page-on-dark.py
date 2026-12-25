BUG = "深色纸的文档板上，荧光笔涂在白页上看不见（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "    return !sheets[sheetAt(boxes, (box.y0 + box.y1) / 2)].src;"
NEW = "    return true;"
TESTS = ["tests/e2e/test_brushes.py::test_highlighting_a_white_page_on_dark_paper"]
