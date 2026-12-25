BUG = "035 审查 B4：同时来很多张大图，没轮到的也读进内存"
FILE = "whiteboard/routes/pictures.py"
OLD = "        async with lock, self._slots:\n"
NEW = "        async with contextlib.nullcontext():\n"
TESTS = [
    "tests/test_pictures.py::test_uploads_wait_their_turn_before_their_content_is_read",
]
