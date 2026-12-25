BUG = "擦不掉的内容带着遮罩：屏幕上把它下面的笔迹挖断，导出却是好的（034 第 12 条）"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "const masked = erase && stroke.m"
NEW = "const masked = stroke.m"
TESTS = ["tests/e2e/test_content_kinds.py::test_a_mask_on_content_the_eraser_cannot_touch_leaves_no_hole"]
