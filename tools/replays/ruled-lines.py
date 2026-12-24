BUG = "在答题横线上打字，从第二行起字压在线上（024，用户 2026-12-24 的样卷）"
FILE = "packages/inksync/inksync/web/text.js"
OLD = "return stroke.lh > 0 ? stroke.lh : (stroke.fs || 18) * LINE_HEIGHT;"
NEW = "return (stroke.fs || 18) * LINE_HEIGHT;"
TESTS = [
    "tests/e2e/test_text_on_lines.py::test_a_long_answer_wraps_onto_the_next_rule",
    "tests/e2e/test_text_on_lines.py::test_a_click_before_the_rules_are_known",
]
