BUG = "断线时在文字框里写的字，框被别的设备删了就没了"
FILE = "packages/inksync/inksync/latetext.py"
OLD = "        elif current is None:\n            if wrote:\n"
NEW = "        elif current is None:\n            if False:\n"
TESTS = ["tests/e2e/test_offline_text.py::test_words_written_offline_survive_the_box_being_deleted"]
