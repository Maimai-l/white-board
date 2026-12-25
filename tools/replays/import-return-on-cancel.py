BUG = "导入对话框里按 Tab 到「取消」再按回车，做的是「导入」（033，C2 之后留下的）"
FILE = "whiteboard/web/static/js/ui-import.js"
OLD = "        if (event.target instanceof HTMLButtonElement) return false;\n"
NEW = ""
TESTS = [
    "tests/e2e/test_keys_behind.py::test_return_on_cancel_cancels",
    "tests/e2e/test_keys_behind.py::test_return_presses_the_other_buttons_of_the_import_dialog_too",
]
