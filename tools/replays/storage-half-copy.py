BUG = "另存到一半磁盘满，每次留下一块半截的白板"
FILE = "packages/inksync/inksync/storage.py"
OLD = "    with tempfiles.beside(target) as tmp:\n        shutil.copy2(source, tmp)\n        os.replace(tmp, target)\n"
NEW = "    shutil.copy2(source, target)\n"
TESTS = ["packages/inksync/tests/test_storage_outside.py::test_a_copy_cut_short_by_a_full_disk_is_removed"]
