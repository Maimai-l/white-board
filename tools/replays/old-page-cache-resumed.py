BUG = "Mac 升级时 iPad 还开着旧版本的页面：它存的那份缺字段，新页面照着接着用，再挪一下就存成钢笔（034 第 12 条）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "(cached.build === BUILD && cached.epoch)"
NEW = "cached.epoch"
TESTS = ["tests/e2e/test_content_kinds.py::test_a_page_of_the_old_version_left_its_copy_behind"]
