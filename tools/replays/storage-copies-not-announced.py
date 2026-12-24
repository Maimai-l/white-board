BUG = "033 A5：别处改过的那份另存之后，白板库里要等下一次刷新才看得到"
FILE = "packages/inksync/inksync/hub.py"
OLD = '            self._emit("kept", meta["id"], _copy_meta(meta))\n'
NEW = ""
TESTS = ["tests/test_storage_safety.py::test_the_other_version_shows_up_in_the_library_by_itself"]
