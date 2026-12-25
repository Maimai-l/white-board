BUG = "点一下打字，字号要看附近的字，不是整页一个字号（024，用户 2026-12-24）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "const base = this.sizeNear(point) || this.contextBase(point);"
NEW = "const base = this.contextBase(point);"
TESTS = [
    "tests/e2e/test_text_size_nearby.py::test_text_typed_beside_other_text_is_as_tall",
    "tests/e2e/test_text_size_nearby.py::test_turned_and_cropped_pages",
]
