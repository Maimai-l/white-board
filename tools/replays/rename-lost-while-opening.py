BUG = "打开白板的一瞬间改名，名字没改成（033 的 A5）"
FILE = "whiteboard/hub.py"
OLD = " or self.core.is_loading(board_id):"
NEW = ":"
TESTS = ["tests/test_storage_safety.py::test_a_rename_just_as_the_board_is_read_is_kept"]
