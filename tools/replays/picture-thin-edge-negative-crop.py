BUG = "035 审查 B8：很薄的图拖边，算出负的裁剪，服务端不收"
FILE = "packages/inksync/inksync/web/pictures.js"
OLD = "const grow = length / k > whole;"
NEW = "const grow = Math.max(length / k, MIN_KEPT, MIN_SHOWN / k) > whole;"
TESTS = ["tests/e2e/test_pictures.py::test_dragging_the_edge_of_a_very_thin_picture_past_the_other_edge"]
