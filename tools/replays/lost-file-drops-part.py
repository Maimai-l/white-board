BUG = "Wi-Fi 抖一下丢了一个文件，那一块就一直缺着，要自己刷新（033 的 B3）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "  } else if (reloadOnce()) return;"
NEW = "  }"
TESTS = ["tests/e2e/test_broken_parts.py::test_a_file_lost_once_is_fetched_again"]
