BUG = "一台设备正在拖动时，另一台写的一笔画偏几个像素，直到下次整屏重画"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "if (this.offset || this.viewDirty || kindOf(stroke).under) {"
NEW = "if (this.offset || kindOf(stroke).under) {"
TESTS = [
    "tests/e2e/test_pan_render.py::test_a_stroke_that_arrives_between_the_move_and_the_next_frame_lands_in_place",
]
