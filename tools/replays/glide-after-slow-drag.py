BUG = "页面正忙时慢慢拖动视野，松手后滑出去很远"
FILE = "packages/inksync/inksync/web/input-gesture.js"
OLD = "    const now = event.timeStamp;"
NEW = "    const now = performance.now();"
TESTS = ["tests/e2e/test_canvas.py::test_a_slow_drag_handled_late_does_not_glide"]
