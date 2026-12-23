BUG = "启动时文件不在，页面带着「没有就新建」打开，得到一块空板顶替原来的"
FILE = "packages/inksync/inksync/storage.py"
OLD = "return board_id in self._metas or board_id in self._gone"
NEW = "return board_id in self._metas"
TESTS = ["tests/test_storage_safety.py::test_a_page_that_creates_its_board_does_not_replace_a_missing_one"]
