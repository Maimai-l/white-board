BUG = "审校 2026-12-24 第 10 条：断线时没读到页面上的字，连上以后字号还是不跟旁边走"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (!marks) this.marks.pages.delete(source);"
NEW = "if (!marks) continue;"
TESTS = ["tests/e2e/test_text_size_nearby.py::test_the_text_on_the_page_is_read_again_after_the_connection_comes_back"]
