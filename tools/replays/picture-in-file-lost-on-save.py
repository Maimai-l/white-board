BUG = "035：旧版本导入过带图片的白板文件，升级后打开、写一笔、存盘，文件里的图片没了"
FILE = "packages/inksync/inksync/storage.py"
OLD = "            marks = _marks_in(raw, payload)\n            self.unpack(payload)\n"
NEW = "            marks = _marks_in(raw, payload)\n"
TESTS = [
    "tests/test_picture_keep.py::test_a_board_file_put_into_the_folder_by_hand_or_by_an_older_version_gives_up_its_pictures"
]
