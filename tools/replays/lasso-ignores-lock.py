BUG = "圈选能挪走、删掉别的设备正在编辑的文字框（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = "      return !other;\n"
NEW = "      return true;\n"
TESTS = ["tests/e2e/test_keys_behind.py::test_a_loop_leaves_out_the_box_someone_else_is_typing_in"]
