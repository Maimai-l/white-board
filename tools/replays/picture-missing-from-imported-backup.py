BUG = "035：从备份里导入一块白板，图片都是灰框"
FILE = "whiteboard/hub.py"
OLD = "            await asyncio.to_thread(self.store.pictures.bring, path)\n"
NEW = "            pass\n"
TESTS = ["tests/test_picture_keep.py::test_a_board_imported_from_a_backup_finds_its_pictures_there"]
