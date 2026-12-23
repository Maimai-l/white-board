BUG = "设置里的「前往」点了没反应（026）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "    if (this.ui.gallery) this.ui.closeGallery();\n    this.justArrived = false;"
NEW = "    this.justArrived = false;"
TESTS = ["tests/e2e/test_device_jump.py::test_go_from_the_library_settings_closes_the_library_and_jumps"]
