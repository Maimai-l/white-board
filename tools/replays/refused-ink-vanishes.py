BUG = "Mac 不收的内容从屏幕上消失，没有提示（033 的 A17）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "if (!(held || cleared || refused) ||"
NEW = "if (!(held || cleared) ||"
TESTS = ["tests/e2e/test_refused_ink.py"]
