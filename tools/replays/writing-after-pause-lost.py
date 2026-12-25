BUG = "写 L，竖画写完停了一下再往右写：后面那一横没了，撤销也找不回来（037 审查）"
FILE = "packages/inksync/inksync/web/input.js"
OLD = """    if (draw.shape) this.dragShape(draw);

"""
NEW = """    if (draw.shape) {
      this.dragShape(draw);
      return;
    }

"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_what_is_written_after_a_pause_comes_back_with_undo"]
