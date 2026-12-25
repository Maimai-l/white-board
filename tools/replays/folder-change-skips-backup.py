BUG = "换到以前的白板库时没备份成，以后也不再补（1.3.1 审查，033 的 A15）"
FILE = "whiteboard/app.py"
OLD = '            self.config.last_version = backup.opened_by(self.config.data_dir) or ""\n'
NEW = ""
TESTS = ["tests/test_startup.py::test_a_folder_that_was_not_backed_up_when_chosen_is_backed_up_at_the_next_start"]
