BUG = "一条消息里列几万个编号，挤掉别人说好由自己发的"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        for cid in left[:MAX_CLAIMS]:\n"
NEW = "        for cid in left:\n"
TESTS = ["packages/inksync/tests/test_remembered_ops.py::test_a_long_list_of_ids_does_not_push_out_what_others_claimed"]
