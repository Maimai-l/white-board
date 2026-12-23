BUG = "断线时的旧改动连上后盖掉别的设备后写的字"
FILE = "packages/inksync/inksync/latetext.py"
OLD = 'elif current.get("x") in (before, stroke["x"]):'
NEW = "elif current is not None:"
TESTS = ["tests/e2e/test_offline_text.py::test_words_written_on_both_sides_are_both_kept"]
