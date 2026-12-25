BUG = "保存到一半时又改了名字，存完不接着存（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "            runtime.save_again = True\n            return"
NEW = "            return"
TESTS = ["tests/contract/test_kernel_contract.py::test_renaming_while_a_save_is_going_on_is_saved_right_after"]
