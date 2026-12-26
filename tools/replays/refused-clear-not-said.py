BUG = "断线时写一笔再清空，连上后只说会自动重试，没有说清空没有做成（033 待办）"
FILE = "whiteboard/web/static/js/app.js"
OLD = 'const kind = cleared ? "clear" : refused ? "refused" : "ink";'
NEW = 'const kind = refused ? "refused" : "ink";'
TESTS = [
    "tests/e2e/test_ink_kept.py::test_a_refused_clear_is_said_even_right_after_refused_ink",
]
