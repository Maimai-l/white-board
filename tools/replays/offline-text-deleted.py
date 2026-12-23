BUG = "断线时在文字框里写的字，框被别的设备删了就没了"
FILE = "packages/inksync/inksync/textmerge.py"
OLD = "            if not same_box(before, mine):\n"
NEW = "            if False:\n"
TESTS = [
    "tests/e2e/test_offline_text.py::test_words_written_offline_survive_the_box_being_deleted",
    "tests/e2e/test_offline_text.py::test_a_box_moved_offline_stays_when_it_was_deleted_meanwhile",
]
