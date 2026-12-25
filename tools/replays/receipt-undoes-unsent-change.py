BUG = "写完马上擦掉或拖走，这一笔的回执正好这时到：擦掉的又冒出来，拖着的跳回原处"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = (
    "        if (mine) {\n          this.renumber(op.strokes);\n          this.remark(op.strokes);\n        }\n"
    "        else this.settle(op"
)
NEW = "        this.settle(op"
TESTS = [
    "tests/e2e/test_offline_state.py::test_ink_bitten_just_before_its_receipt_stays_bitten",
    "tests/e2e/test_offline_state.py::test_ink_erased_just_before_its_receipt_stays_erased",
    "tests/e2e/test_offline_state.py::test_ink_being_dragged_stays_under_the_mouse_when_its_receipt_arrives",
]
