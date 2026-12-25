BUG = "横线上的答案全选再打字，跳到这一排的第一条线（024，第二轮审查 2026-12-24）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "const range = stroke && stroke.lh ? selectionIn(this.editor) : null;"
NEW = "const range = null;"
TESTS = [
    "tests/e2e/test_text_on_lines.py::test_replacing_part_of_an_answer_and_the_empty_rules_above",
    "tests/e2e/test_text_on_lines.py::test_pinyin_over_the_empty_rules_too",
]
