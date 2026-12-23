BUG = "033 A15 复核：没有硬链接的磁盘上，升级几次以后旧备份占满了地方，白板再也备份不了"
FILE = "whiteboard/backup.py"
OLD = "        if self._urgent and not self._fits(needed):\n"
NEW = "        if False:\n"
TESTS = [
    "tests/test_backup.py::test_every_later_upgrade_still_backs_up_the_boards",
    "tests/test_backup.py::test_older_backups_give_way_when_the_boards_do_not_fit",
]
