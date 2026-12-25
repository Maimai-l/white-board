BUG = "035 锁定：锁住的图片还点得中，挡着手指翻页"
FILE = "whiteboard/web/static/js/picture-tool.js"
OLD = "if (isPicture(stroke) && !stroke.lock && (!best"
NEW = "if (isPicture(stroke) && (!best"
TESTS = ["tests/e2e/test_picture_groups.py::test_a_locked_picture_is_like_print"]
