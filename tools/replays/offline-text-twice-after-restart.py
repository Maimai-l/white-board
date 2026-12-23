BUG = "回执没到又重开了 Mac 应用，退格过的字重发之后重复、错乱"
FILE = "packages/inksync/inksync/storage.py"
OLD = '            **({"cids": list(cids[-MAX_CIDS:])} if cids else {}),\n'
NEW = ""
TESTS = ["tests/e2e/test_offline_text.py::test_backspaced_words_are_not_repeated_after_lost_receipts_and_a_restart"]
