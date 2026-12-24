BUG = "一步里有一笔不合法，那一笔悄悄丢掉，这台一直显示着（033 的 A17）"
FILE = "packages/inksync/inksync/models.py"
OLD = """        if stroke is None:
            return None
        strokes.append(stroke)
"""
NEW = """        if stroke is None:
            continue
        strokes.append(stroke)
"""
TESTS = [
    "tests/e2e/test_offline_state.py::test_one_stroke_the_mac_refuses_does_not_take_the_others_with_it",
    "tests/contract/test_kernel_contract.py::test_one_bad_stroke_in_an_op_is_not_dropped_on_the_quiet",
]
