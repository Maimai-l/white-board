BUG = "iPad App 自己带着页面时，放到白板上的图片传到 Mac 是空的，Mac 上一直是灰框（041 第 1 步合并时发现）"
FILE = "packages/inksync/inksync/web/picture-upload.js"
OLD = """  const data = appHost() ? await body.arrayBuffer() : body;"""
NEW = """  const data = body;"""
TESTS = ["tests/e2e/test_ipad_away.py::test_a_picture_added_away_from_the_mac_reaches_it_later"]
