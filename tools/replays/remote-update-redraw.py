BUG = "收到别的设备的更新不重画：另一台还画在老位置（审校 14）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));
        this.renderer.requestFull();"""
NEW = """        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));"""
TESTS = [
    "tests/e2e/test_sync_on_screen.py::test_ink_moved_with_the_lasso_leaves_its_old_place_on_the_other_screen",
    "tests/e2e/test_sync_on_screen.py::test_a_moved_text_box_leaves_its_old_place_on_the_other_screen",
]
