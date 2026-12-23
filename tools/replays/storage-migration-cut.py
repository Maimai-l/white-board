BUG = "033 A14：从 1.0.x 迁移到一半中断，空文件夹、排序、当前白板丢失"
FILE = "packages/inksync/inksync/storage.py"
OLD = "        self._read_legacy()\n        rows, gone = self._load_index()\n"
NEW = '        if not (self.root / "index.sqlite").exists():\n            self._read_legacy()\n        rows, gone = self._load_index()\n'
TESTS = ["tests/test_storage_safety.py::test_a_migration_that_was_killed_is_finished_on_the_next_start"]
