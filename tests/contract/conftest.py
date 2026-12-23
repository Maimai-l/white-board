"""契约测试的准备：导入路径、选适配、放进故意改坏的地方。"""

import importlib
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import breakages  # noqa: E402

breakages.install_from_env()


@pytest.fixture(scope="session")
def adapter():
    return importlib.import_module(os.environ.get("WB_CONTRACT_ADAPTER", "adapter_inksync"))
