BUG = "拷贝地址的那一刻正好有设备连上，按钮一直写「拷贝」，像没拷贝成"
FILE = "whiteboard/web/static/js/ui-settings.js"
OLD = "          this.sayCopied();"
NEW = "          sayCopied();"
TESTS = [
    "tests/e2e/test_mac_panels.py::test_copied_shows_when_the_device_list_changes_while_the_address_is_being_copied"
]
