BUG = "没有改动的回执抢在别人的改动前面，这时断线少一步（033 的 C7）"
FILE = "packages/inksync/inksync/hub.py"
OLD = """        if ops:
            ack["seq"] = runtime.seq  #"""
NEW = """        if True:
            ack["seq"] = runtime.seq  #"""
TESTS = ["tests/fault/test_random_sessions.py::test_an_ack_never_runs_ahead_of_the_ops_it_counts"]
