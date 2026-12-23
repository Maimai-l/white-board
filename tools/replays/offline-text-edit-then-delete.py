BUG = "断线时改了字又删掉，别人后写的字跟着一起没了"
FILE = "packages/inksync/inksync/textmerge.py"
OLD = " and not same_box(before, cur):\n"
NEW = " and False:\n"
TESTS = ["tests/e2e/test_offline_text.py::test_a_box_edited_and_then_deleted_offline_keeps_what_the_other_side_wrote"]
