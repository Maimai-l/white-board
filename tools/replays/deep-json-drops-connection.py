BUG = "嵌套几万层的 JSON 让接口答 500，同步连接断开（2026-12-26 异常请求查出）"
FILE = "packages/inksync/inksync/models.py"
OLD = "    except RecursionError as exc:\n"
NEW = "    except ZeroDivisionError as exc:\n"
TESTS = ["tests/test_bad_requests.py"]
