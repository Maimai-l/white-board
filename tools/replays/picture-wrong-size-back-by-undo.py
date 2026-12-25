BUG = "035 审查：图片的大小改正以后再撤销，错的大小又回到所有设备"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    this.correctPictures(); // 记下这一步的时候大小可能还没改正，别把错的带回来\n"
NEW = ""
TESTS = [
    "tests/e2e/test_pictures.py::test_undoing_does_not_bring_a_wrong_size_back",
]
