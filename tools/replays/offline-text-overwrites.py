BUG = "断线时的旧改动连上后盖掉别的设备后写的字"
FILE = "packages/inksync/inksync/textmerge.py"
OLD = "        merged = merge_box(before, cur, mine, work)\n"
NEW = "        merged = mine\n"
TESTS = [
    "tests/e2e/test_offline_text.py::test_words_written_on_both_sides_are_both_in_the_box",
    "tests/e2e/test_offline_text.py::test_wifi_that_drops_unnoticed_while_typing",
]
