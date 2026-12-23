BUG = "033 A4：两个进程开同一个存储目录，后存的盖掉先存的"
FILE = "packages/inksync/inksync/storage.py"
OLD = "self._lock = dirlock.acquire(self.root, lock_wait)"
NEW = "self._lock = dirlock.DirLock(None)"
TESTS = ["tests/test_storage_safety.py::test_a_second_app_on_the_same_directory_does_not_start"]
