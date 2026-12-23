BUG = "撤销套索的缩放之后屏幕不重画（审校 029 第 7 项）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """      this.sendOp({ op: "update", strokes }, before);
      this.renderer.requestFull();"""
NEW = '      this.sendOp({ op: "update", strokes }, before);'
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_each_lasso_action_is_undone_in_one_step"]
