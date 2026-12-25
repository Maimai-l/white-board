BUG = "白板的内容还没读到时，「仍然编辑」点了没反应（033，审查 R13）"
FILE = "whiteboard/web/static/js/ui-dialogs.js"
OLD = "    const read = !NOT_READ.has(locked.reason);\n"
NEW = "    const read = true;\n"
TESTS = [
    "tests/e2e/test_locked.py::test_a_board_whose_file_is_not_there_yet_does_not_offer_to_edit",
]
