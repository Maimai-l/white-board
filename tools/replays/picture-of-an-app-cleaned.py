BUG = "035：图片只在某个应用的白板里用着，或者只在解除只读前的备份里，被当成没人用的清掉了"
FILE = "whiteboard/picturekeep.py"
OLD = '            folders += [space / part for space in spaces.iterdir() for part in ("boards", "backups/locked")]\n'
NEW = "            pass\n"
TESTS = ["tests/test_picture_keep.py::test_a_picture_in_the_board_of_an_app_or_in_a_backup_of_a_locked_board_stays"]
