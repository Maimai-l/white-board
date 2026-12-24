BUG = "文档页上打字超出页面宽度不换行，写到页面外面（040，用户 2026-12-24）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (edge === null || next.p[3] <= edge + EDGE_EPS) return next;"
NEW = "return next;"
TESTS = [
    "tests/e2e/test_text_wrap.py::test_chinese_typed_on_a_pdf_page_wraps_at_the_body_text",
    "tests/e2e/test_text_wrap.py::test_notes_and_pictures_wrap_at_the_edge_of_the_paper",
]
