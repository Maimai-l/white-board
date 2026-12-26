BUG = "退出 Mac 应用时还有没存上的，照常退出，写的丢了（033 的 A8）"
FILE = "whiteboard/app.py"
OLD = "                return False\n        except Exception:  # noqa: BLE001 - 不管什么原因\n"
NEW = "                pass\n        except Exception:  # noqa: BLE001 - 不管什么原因\n"
TESTS = ["tests/test_startup.py::test_quitting_with_strokes_that_cannot_be_saved_asks_first"]
