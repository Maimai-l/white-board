BUG = "033 A14：space.json 先读不出来、后来读到的是坏的，坏的那份被直接盖掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "                if self._corrupt:\n                    self._set_aside()\n"
NEW = ""
TESTS = ["packages/inksync/tests/test_storage_outside.py::test_space_data_that_turns_out_to_be_damaged_is_kept_aside"]
