BUG = "升级前的备份里没有应用（刷题一类）里写的白板，恢复之后全没了（1.3.1 审查，033 的 A15）"
FILE = "whiteboard/backup.py"
OLD = 'for folder in ("boards", "spaces"):'
NEW = 'for folder in ("boards",):'
TESTS = ["tests/test_backup.py::test_a_backup_also_restores_the_boards_of_apps"]
