BUG = "035 审查时发现：拖着笔迹时文档插入了一页，松手以后笔迹跑到别的页上"
FILE = "whiteboard/web/static/js/lasso.js"
OLD = '    app.on("synced", () => this.refresh()); // 整块换过内容时只有这个，没有 change\n'
NEW = ""
TESTS = ["tests/e2e/test_place_pictures.py::test_a_page_is_added_while_something_is_dragged"]
