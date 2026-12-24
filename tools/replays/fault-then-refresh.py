BUG = "界面处理别人写的一笔时出错，这台没有显示；接着写、再刷新，那一笔还是看不到"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "!!this.waiting || this.net.astray || "
NEW = "!!this.waiting || "
TESTS = [
    "tests/e2e/test_offline_state.py::test_what_a_fault_kept_off_the_screen_is_there_after_a_refresh",
    "tests/e2e/test_offline_state.py::test_what_a_fault_kept_off_the_screen_is_there_after_another_board",
]
