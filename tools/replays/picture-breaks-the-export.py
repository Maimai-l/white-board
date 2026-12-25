BUG = "035 审查 A2：一张图出了没料到的错，整块白板导不出"
FILE = "whiteboard/picturepdf.py"
OLD = "except (RuntimeError, OSError) as exc:"
NEW = "except OSError as exc:"
TESTS = [
    "tests/test_picture_export.py::test_whatever_goes_wrong_with_one_picture_the_rest_is_exported",
]
