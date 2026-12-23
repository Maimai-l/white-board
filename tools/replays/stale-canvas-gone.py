BUG = "落笔时发现画布大小不对，却不改（审校 8）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """        reportError("pad 落笔时画布大小不对", stale);
        this.renderer.resize();"""
NEW = """        reportError("pad 落笔时画布大小不对", stale);
"""
TESTS = ["tests/e2e/test_resize_guards.py::test_pen_down_repairs_the_canvas_when_nothing_reported_the_resize"]
