BUG = "035 审查 B5：导入的白板缺图片，只有灰框，没有说"
FILE = "whiteboard/app.py"
OLD = "            if missing:\n"
NEW = "            if False:\n"
TESTS = [
    "tests/test_picture_keep.py::test_a_board_imported_without_its_pictures_says_how_many_are_missing",
]
