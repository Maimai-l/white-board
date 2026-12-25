BUG = "拖动选中的字，字被删掉了又没有放下"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = 'event.inputType === "deleteByDrag" || '
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines.py::test_dragging_selected_words_does_not_lose_them"]
