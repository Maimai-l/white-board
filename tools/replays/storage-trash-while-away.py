BUG = "033 A7：文件不在时把没打开的白板移进回收站，显示移走了，文件一回来又出现"
FILE = "whiteboard/store.py"
OLD = "        if mtime is None:\n            return False  # 文件不在，没有改成；rewrite_meta 里记过日志\n"
NEW = ""
TESTS = ["tests/test_storage_safety.py::test_a_board_whose_file_is_away_is_not_changed_only_in_the_list"]
