BUG = "033 C6：白板打不开时，给每台设备的原因里带着这台电脑上的完整路径"
FILE = "packages/inksync/inksync/storage.py"
OLD = '"reason": "unreadable", "detail": _why(exc)}'
NEW = '"reason": "unreadable", "detail": str(exc)}'
TESTS = ["tests/test_storage_safety.py::test_devices_are_not_told_where_the_files_are"]
