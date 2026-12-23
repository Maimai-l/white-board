BUG = "幽灵空白页，报无法删除（020）"
FILE = "whiteboard/models.py"
OLD = 'return {"mode": "fixed", "width": round(width, 2), "height": round(height, 2)}'
NEW = 'return {"mode": "fixed", "width": width, "height": height}'
TESTS = [
    "tests/test_models.py::test_doc_canvas_survives_sanitizing_for_every_page_count",
    "tests/e2e/test_doc_pages.py::test_a_blank_page_between_real_a4_pages_can_be_deleted",
]
