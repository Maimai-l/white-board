BUG = "断线时写在第 2 页，别人在前面插了一页，连上以后落到别的页上（033 的 A23）"
FILE = "whiteboard/hub.py"
OLD = "replace_board(board_id, meta, strokes, moved)"
NEW = "replace_board(board_id, meta, strokes)"
TESTS = ["tests/e2e/test_offline_state.py::test_ink_written_offline_stays_on_its_page_when_a_page_is_added_before_it"]
