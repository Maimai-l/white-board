BUG = "刚打开白板库就按回车，按到的是被盖住的「白板库」按钮，选中的白板没打开（034 的 9.4）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = 'event.key === "Enter" && button && this.gallery.contains(button)'
NEW = 'event.key === "Enter" && button'
TESTS = [
    "tests/e2e/test_keys_behind.py::test_return_opens_the_selected_board_not_the_button_behind_the_library",
]
