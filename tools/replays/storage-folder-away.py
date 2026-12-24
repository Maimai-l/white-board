BUG = "文件夹里有一块白板的文件不在，给文件夹改名后它不在任何文件夹里，重启又冒出旧文件夹"
FILE = "whiteboard/store.py"
OLD = "        if left and not moved:\n            return False\n"
NEW = ""
TESTS = ["tests/test_storage_safety.py::test_a_folder_keeps_the_board_whose_file_is_away"]
