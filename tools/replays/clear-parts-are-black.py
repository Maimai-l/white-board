BUG = "导入带透明的 PNG，透明的地方是黑的（033 的 C5）"
FILE = "whiteboard/docs.py"
OLD = '        has_alpha = source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info\n'
NEW = '        has_alpha = source.mode in ("RGBA", "LA", "P") and "transparency" in source.info\n'
TESTS = ["tests/e2e/test_small_lost_things.py::test_the_clear_parts_of_a_picture_are_not_black"]
