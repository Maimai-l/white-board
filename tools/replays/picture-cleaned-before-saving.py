BUG = "035：图片刚放到开着的白板上、还没存盘，文件被当成没人用的清掉了"
FILE = "whiteboard/picturekeep.py"
OLD = "        used |= set(live)\n"
NEW = ""
TESTS = [
    "tests/test_picture_keep.py::test_a_picture_used_only_in_a_board_that_is_not_saved_yet_stays",
    "tests/test_picture_keep.py::test_a_deleted_picture_can_be_brought_back_as_long_as_the_board_is_open",
]
