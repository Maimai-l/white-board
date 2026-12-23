BUG = "竖屏时尺子拖不到底（026）"
FILE = "whiteboard/web/static/js/ruler-view.js"
OLD = "if (this.observer) this.observer.observe(stage);"
NEW = ""
TESTS = ["tests/e2e/test_ruler.py::test_after_turning_the_ipad_the_ruler_reaches_the_bottom"]
