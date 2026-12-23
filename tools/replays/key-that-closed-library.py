BUG = "按 Esc 关上白板库，那一下又落到白板上，把选中的取消了（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "event.defaultPrevented || this.ui.gallery"
NEW = "this.ui.gallery"
TESTS = ["tests/e2e/test_keys_behind.py::test_delete_in_the_library_does_not_delete_the_ink_selected_behind_it"]
