BUG = "033 A7：启动时文件暂时读不出，之后改名把画布大小、文件夹、文档信息清空"
FILE = "packages/inksync/inksync/storage.py"
OLD = "_rebase(meta, base, current)"
NEW = "meta"
TESTS = ["packages/inksync/tests/test_storage.py::test_a_file_unreadable_at_startup_keeps_its_metadata"]
