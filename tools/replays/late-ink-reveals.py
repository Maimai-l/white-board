BUG = "晚到的字和别人的合并之后，回执把那块白板上别人写的带给了看不到它的设备"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        if ops and (here or not sent):\n"
NEW = "        if ops:\n"
TESTS = ["tests/test_late_ink.py::test_late_words_do_not_reveal_what_others_wrote_there"]
