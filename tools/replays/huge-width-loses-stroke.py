BUG = "线宽写成超大整数的一笔没有收下，发送的一方也收不到答复（2026-12-26 改坏的同步消息查出）"
FILE = "packages/inksync/inksync/models.py"
OLD = "    except (OverflowError, TypeError, ValueError):  # 忽略：笔画里"
NEW = "    except (TypeError, ValueError):  # 忽略：笔画里"
TESTS = ["tests/test_bad_requests.py::test_a_stroke_with_one_bad_field_is_kept"]
