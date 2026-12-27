BUG = "Mac 上在页边点一下打字，或者把页边的字放大，一行只剩一个字，竖成一列（1.3.8 的发版检查在 Mac 上跑浏览器测试时发现）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "const TWO_CHARACTERS = 2.1;"
NEW = "const TWO_CHARACTERS = 2;"
TESTS = [
    "tests/e2e/test_text_wrap.py::test_two_characters_fit_at_the_edge_when_the_font_is_a_little_wider_than_its_size"
]
