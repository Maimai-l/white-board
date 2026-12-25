BUG = "在横线上打粗体时粘贴几行，中间几行变成细体"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = 'if (!this.session.stroke.lh || !text.includes("\\n")) {'
NEW = "if (text) {"
TESTS = ["tests/e2e/test_text_on_lines.py::test_bold_goes_on_across_pasted_rows"]
