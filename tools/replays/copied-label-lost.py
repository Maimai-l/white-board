BUG = "刚拷贝了地址就有设备连上，「已拷贝」马上变回「拷贝」"
FILE = "whiteboard/web/static/js/ui-settings.js"
OLD = "    sayCopied();\n    this.sayCopied"
NEW = "    this.sayCopied"
TESTS = ["tests/e2e/test_mac_panels.py::test_copied_stays_when_the_device_list_changes"]
