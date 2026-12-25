BUG = "新换的界面一打开就报错，要自动退回上一份（045）"
FILE = "whiteboard/webwatch.py"
OLD = "        if idle < IDLE and stuck < STUCK and waited < WAITING:\n"
NEW = "        if bundle:\n"
TESTS = ["tests/e2e/test_web_bundle.py::test_a_broken_interface_goes_back_by_itself"]
