BUG = "035 审查：裁剪没点完成时文档插入了一页，点完成以后图片跑到别的页上"
FILE = "whiteboard/web/static/js/picture-tool.js"
OLD = '    app.on("synced", () => this.refresh()); // 整块换过内容时只有这个，没有 change\n'
NEW = ""
TESTS = ["tests/e2e/test_place_pictures.py::test_a_page_is_added_while_cropping"]
