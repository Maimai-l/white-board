BUG = "035 审查 B5：从 exFAT 盘的备份里导入白板，图片都是灰框"
FILE = "whiteboard/originals.py"
OLD = 'for name, where in {**_listed(folder), **_own(folder / "docs")}.items()'
NEW = 'for name, where in _own(folder / "docs").items()'
TESTS = [
    "tests/test_picture_keep.py::test_a_board_imported_from_a_backup_on_a_disk_without_hard_links_finds_its_pictures",
]
