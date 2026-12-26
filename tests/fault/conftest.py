"""故障测试的准备：导入路径、选服务端、放进故意改坏的地方。"""

import importlib
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
for folder in (HERE.parent / "contract", HERE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import breakages  # noqa: E402

breakages.install_from_env()


@pytest.fixture(scope="module")
def page_device(tmp_path_factory):
    """真的页面代码当设备，在 node 里跑。"""
    from device import Pages

    pages = Pages(tmp_path_factory.mktemp("pages"))
    yield pages.device
    pages.close()


@pytest.fixture(scope="session")
def backend():
    return importlib.import_module(os.environ.get("WB_FAULT_SERVER", "server_inksync"))
