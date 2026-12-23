BUG = "回收站里的白板在另一台电脑上恢复、接着写了，这台照样到期清理掉"
FILE = "whiteboard/store.py"
OLD = 'if any([self.core.refresh(m["id"]) for m in metas if models.trashed_at(m) is not None]):'
NEW = "if False:"
TESTS = ["tests/test_storage_safety.py::test_a_board_restored_on_another_computer_survives_the_trash_here"]
