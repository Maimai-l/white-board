BUG = "窗口变了却没收到 resize 时，画面不会自己改对（审校 7）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "if (observer) observer.observe(this.renderer.base);"
NEW = ""
TESTS = ["tests/e2e/test_resize_guards.py::test_the_screen_is_redrawn_at_the_new_size_without_touching_it"]
