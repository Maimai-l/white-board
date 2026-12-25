BUG = "035 审查 B6：图片文件坏了，再贴同一张也修不好"
FILE = "whiteboard/picturefiles.py"
OLD = "if path is None or not _holds(path, body):"
NEW = "if path is None:"
TESTS = [
    "tests/test_picture_keep.py::test_pasting_a_picture_again_repairs_its_damaged_file",
]
