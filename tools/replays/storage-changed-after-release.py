BUG = "033 A5：白板从内存释放之后文件被换掉，重连的设备一直显示旧内容"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if before and (before.version is None or before.version != self.storage.version_of(board_id)):\n"
NEW = "        if False:\n"
TESTS = [
    "packages/inksync/tests/test_outside_while_open.py::test_a_reconnecting_device_gets_the_whole_board_if_the_file_changed"
]
