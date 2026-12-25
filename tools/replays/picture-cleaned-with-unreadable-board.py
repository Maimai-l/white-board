BUG = "035：有一块白板暂时读不出来，它用着的图片被当成没人用的清掉了"
FILE = "whiteboard/picturekeep.py"
OLD = '            log.warning("picturekeep：有白板读不出来，这次不清理图片：%s", exc)\n            return None\n'
NEW = '            log.warning("picturekeep：有白板读不出来，这次不清理图片：%s", exc)\n'
TESTS = ["tests/test_picture_keep.py::test_nothing_is_deleted_while_a_board_cannot_be_read"]
