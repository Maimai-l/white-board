BUG = "打字时按 ⌘− 字反而变大（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = """        event.preventDefault();
        this.stepSize(-1);"""
NEW = """        event.preventDefault();
        this.stepSize(1);"""
TESTS = ["tests/e2e/test_text_on_screen.py::test_command_plus_and_minus_change_the_size_on_both_screens"]
