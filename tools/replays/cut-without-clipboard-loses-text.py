BUG = "套索没载入时没有剪贴板，剪切文字框把字删掉了（033 的 B3）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "    if (lasso.missing) {"
NEW = "    if (false) {"
TESTS = ["tests/e2e/test_broken_parts.py::test_text_is_not_lost_when_there_is_no_clipboard"]
