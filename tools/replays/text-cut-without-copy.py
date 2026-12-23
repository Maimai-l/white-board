BUG = "右键剪切文字之后粘不出来（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = 'if (action === "copy" || action === "cut") lasso.copyStrokes([stroke]);'
NEW = 'if (action === "copy") lasso.copyStrokes([stroke]);'
TESTS = ["tests/e2e/test_text_on_screen.py::test_right_click_cut_or_copy_text_and_paste_it"]
