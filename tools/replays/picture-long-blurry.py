BUG = "035 审查遗留：很长的截图在屏幕上发糊，1170×16000 只给 300 宽"
FILE = "whiteboard/pictureworker.py"
OLD = "own = min(max(width, height), math.sqrt(width * height / VIEW_SHAPE))"
NEW = "own = max(width, height)"
TESTS = [
    "tests/test_pictures.py::test_a_long_screenshot_is_shown_wide_enough_to_read",
]
