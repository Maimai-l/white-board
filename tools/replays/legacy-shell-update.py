BUG = "旧外壳为什么没有自动提示更新（12-13）"
FILE = "whiteboard/ipadshell.py"
OLD = "elif _build_key(build) <= _build_key(LEGACY_LAST_BUILD):"
NEW = "elif False:"
TESTS = ["tests/test_ipadshell.py"]
