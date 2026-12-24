BUG = "两台设备同时改同一个文字框，后改的那台停在别人的样子上（027 的多设备测试）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    for (const item of this.pendingHere()) next = applyStep(next, item, id, this.net.merges);\n"
NEW = ""
TESTS = ["tests/e2e/test_devices.py::test_two_devices_moving_the_same_box_at_once_agree_with_everyone"]
