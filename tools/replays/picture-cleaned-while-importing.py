BUG = "035 审查 B2：清理进行中导入用着同一张图的白板，图片被删"
FILE = "whiteboard/picturefiles.py"
OLD = "if not self.hold(src)}"
NEW = "if self.path(src) is None}"
TESTS = [
    "tests/test_picture_keep.py::test_a_board_imported_while_the_sweep_is_running_keeps_its_picture",
]
