BUG = "iPad 上拖动很卡：每帧拖动都整屏重画画布（用户 2026-12-18，backlog 028）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """      onViewChange: () => {
        this.clampView();
        this.renderer.requestView();"""
NEW = """      onViewChange: () => {
        this.clampView();
        this.renderer.requestFull();"""
TESTS = [
    "tests/e2e/test_pan_render.py::test_dragging_moves_the_drawn_ink_with_the_finger_without_repainting_each_frame"
]
