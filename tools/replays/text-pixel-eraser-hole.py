BUG = "像素橡皮划过文字框，后来挪到字下面的笔迹被挖掉一道（034 第 12 条对比前后时发现）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = """  if (!kindOf(stroke).erase) return null; // 擦不掉的不记：记了会把后来挪到它下面的笔迹挖掉一块
"""
NEW = ""
TESTS = ["tests/e2e/test_mac_select.py::test_text_the_pixel_eraser_passed_over_leaves_no_hole_in_ink_moved_under_it"]
