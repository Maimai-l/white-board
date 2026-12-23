BUG = "换一块白板之后剪贴板就空了，粘不过去（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = "if (this.boardId !== app.state.id) this.clear();"
NEW = "if (this.boardId !== app.state.id) this.clear(), (this.clipboard = null);"
TESTS = ["tests/e2e/test_lasso_on_screen.py::test_ink_copied_on_one_board_pastes_on_another"]
