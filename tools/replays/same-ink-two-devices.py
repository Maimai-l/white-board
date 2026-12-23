BUG = "两台设备同时移动同一笔，后改的那台停在别人的样子上（027 的多设备测试）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));\n"
NEW = ""
TESTS = ["tests/e2e/test_devices.py::test_two_devices_moving_the_same_ink_at_once_agree_with_everyone"]
