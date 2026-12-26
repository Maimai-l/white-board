"""浏览器测试里假的本地接口（tests/e2e/support.py）和真的（whiteboard/app.py 的 NativeApi）一样。

1.3.3 的 Mac 窗口少了半个设置页，测试一直是绿的：假接口是手写的，和真的对不上也没有人知道。
"""

from __future__ import annotations

import inspect
import re
from types import SimpleNamespace

import pytest
from e2e.support import NATIVE_INFO, NATIVE_METHODS, native_stub

from whiteboard import resources
from whiteboard.app import NativeApi
from whiteboard.config import Config


def real_methods():
    return {name: call for name, call in inspect.getmembers(NativeApi, inspect.isfunction) if not name.startswith("_")}


def shape(value):
    """只比类型：字典看每一项，数字、字符串看是哪一种。"""
    return {key: shape(item) for key, item in value.items()} if isinstance(value, dict) else type(value).__name__


def test_the_stub_reports_what_the_app_reports(tmp_path):
    real = NativeApi(Config(tmp_path / "config.json"), SimpleNamespace(port=8787)).info()
    assert shape(NATIVE_INFO) == shape(real)


def test_the_stub_has_the_methods_of_the_app():
    assert sorted(NATIVE_METHODS) == sorted(real_methods())


@pytest.mark.parametrize("name", sorted(NATIVE_METHODS))
def test_a_stub_method_takes_no_more_than_the_real_one(name):
    """页面多给一个参数，真的会报错，假的不会：所以假的写了几个参数，也要核对。"""
    given = re.match(r"\((.*?)\) =>", NATIVE_METHODS[name])[1]
    assert (
        len([part for part in given.split(",") if part.strip()])
        <= len(inspect.signature(real_methods()[name]).parameters) - 1
    )


def test_the_page_only_calls_methods_the_app_has():
    scripts = resources.web_dir() / "static" / "js"
    called = set()
    for path in scripts.glob("*.js"):
        called |= set(re.findall(r"(?:\bapi|\.native\(\)|nativeApi\(\))\.(\w+)\(", path.read_text("utf-8")))
    assert called, "没有找到页面里调用本地接口的地方，这条测试白测了"
    assert called <= set(real_methods())


def test_a_wrong_item_is_refused():
    with pytest.raises(AssertionError):
        native_stub(dataDir="/tmp")
