BUG = "清空、应用重启、撤销：很大的不认识的内容发来时没有自己的字段，存成了钢笔线（034 第 12 条）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "                if models.lost_own_fields(one, stroke):"
NEW = "                if False:"
TESTS = [
    "packages/inksync/tests/test_unknown_kinds.py::test_what_can_no_longer_be_completed_is_refused_and_not_saved_as_a_pen",
    "tests/e2e/test_content_kinds.py::test_undoing_a_clear_after_the_app_restarted_saves_nothing_as_a_pen",
]
