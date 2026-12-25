BUG = "另一台电脑已经留好的版本，这台又存一遍（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/storage.py"
OLD = "                    draft = draft._replace(marks=_join(known, draft.marks))\n                    blob, marks = self._finish_draft(body, draft)\n                    _fill(tmp, blob)"
NEW = "                    pass"
TESTS = [
    "packages/inksync/tests/test_two_computers.py::test_a_version_the_other_computer_already_kept_is_not_stored_again"
]
