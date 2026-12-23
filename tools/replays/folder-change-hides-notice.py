BUG = "换了存储目录，磁盘满、没做成升级备份，应用不说（1.3.1 审查，033 的 A15）"
FILE = "whiteboard/app.py"
OLD = "for text in messages + server.notices:"
NEW = "for text in messages:"
TESTS = ["tests/test_startup.py::test_changing_to_a_folder_whose_backup_does_not_fit_says_so"]
