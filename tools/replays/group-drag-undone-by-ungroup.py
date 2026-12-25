BUG = "035 分组：手指拖着一组时别的设备取消了分组，手上这一下被当成内容变了，图片退回原处"
FILE = "whiteboard/web/static/js/local-preview.js"
OLD = 'const counts = (key) => key !== "n" && !COMMON.includes(key) && !key.startsWith("_");'
NEW = 'const counts = (key) => key !== "n" && !key.startsWith("_");'
TESTS = ["tests/e2e/test_picture_groups.py::test_another_device_changes_the_group_under_the_finger"]
