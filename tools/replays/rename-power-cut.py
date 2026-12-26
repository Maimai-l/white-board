BUG = "改名、换文件夹后几秒内断电，改的没了（033 的 A18）"
FILE = "packages/inksync/inksync/hub.py"
OLD = """            self._start_save(board_id, runtime)
        except Exception as exc:  # noqa: BLE001 - 改动还在内存里，自动保存会再存
"""
NEW = """            pass
        except Exception as exc:  # noqa: BLE001 - 改动还在内存里，自动保存会再存
"""
TESTS = ["tests/contract/test_kernel_contract.py::test_the_list_and_the_board_agree_after_a_power_cut"]
