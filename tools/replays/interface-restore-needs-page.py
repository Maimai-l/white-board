BUG = "页面坏了，菜单里的恢复上一版界面不起作用（045）"
FILE = "whiteboard/webbundle.py"
OLD = 'await self._drop("用户要恢复上一版", window=True)'
NEW = 'await self._drop("用户要恢复上一版", window=False)'
TESTS = ["tests/e2e/test_web_bundle.py::test_the_help_menu_works_when_the_page_does_not"]
