BUG = "审校 2026-12-24 第 10 条：正文写到哪里量回来了，正在打的字不重新换行"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (session.auto) this.onInput();"
NEW = ""
TESTS = ["tests/e2e/test_text_wrap.py::test_text_being_typed_wraps_again_once_the_page_is_measured"]
