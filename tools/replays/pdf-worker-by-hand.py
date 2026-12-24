BUG = "手动运行 run.py --pdf-worker 时只打印一段 Python 的报错（审查发现）"
FILE = "whiteboard/docworker.py"
OLD = "    except (IndexError, ValueError, OSError):\n"
NEW = "    except ZeroDivisionError:\n"
TESTS = ["tests/test_pdf_process.py::test_starting_the_worker_by_hand_says_why_not"]
