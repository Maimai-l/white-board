BUG = "035 审查：手指按着图片时别的设备改了它，松手以后这台退回旧样子，两台不一样"
FILE = "whiteboard/web/static/js/local-preview.js"
OLD = "    return !!now && untouched(now, this.held.get(id).seen);"
NEW = "    return !!now;"
TESTS = ["tests/e2e/test_place_pictures.py::test_another_device_turns_the_picture_under_the_finger"]
