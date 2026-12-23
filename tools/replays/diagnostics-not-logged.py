BUG = "页面报来的诊断没有写进 Mac 的日志（审校 029 第 6 项）"
FILE = "whiteboard/routes/diagnostics.py"
OLD = 'log.warning("[诊断] %s", json.dumps(fields, ensure_ascii=False)[:1500])'
NEW = "pass"
TESTS = ["tests/e2e/test_resize_guards.py::test_the_screen_is_redrawn_at_the_new_size_without_touching_it"]
