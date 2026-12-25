BUG = "旧页面给文字框发遮罩，服务端收下：先后打开的两个页面画得不一样（034 第 12 条）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "if stroke is None or not kinds.of(stroke).erasable:"
NEW = "if stroke is None:"
TESTS = ["packages/inksync/tests/test_unknown_kinds.py::test_only_what_the_eraser_can_erase_takes_a_mask"]
