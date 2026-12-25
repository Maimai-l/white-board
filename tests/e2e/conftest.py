"""端到端测试的 fixture：真的开浏览器页面（Mac 端 + iPad 端）互相同步。

没装 Playwright 或找不到浏览器时整个目录自动跳过。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from e2e.gate import Gate
from e2e.support import ENGINE, chromium_path, start_server
from e2e.web_cases import quick, together  # noqa: F401

SCREENSHOTS = Path(os.environ.get("WB_SCREENSHOTS", Path(__file__).resolve().parents[2] / "test-results"))
# 各个测试文件在 CI 上大约跑多少秒：WB_E2E_SHARD 分片时按它分（make e2e-durations 重新生成）
DURATIONS = Path(__file__).with_name("durations.json")


def shard_files(weights, count):
    """把测试文件分成 ``count`` 份，每份的总时长尽量接近：先放最慢的文件，每次放进最轻的那份。
    返回每个文件分到第几份（从 1 起）。"""
    loads = [0.0] * count
    assigned = {}
    for name in sorted(weights, key=lambda name: (-weights[name], name)):
        index = loads.index(min(loads))
        loads[index] += weights[name]
        assigned[name] = index + 1
    return assigned


def pytest_addoption(parser):
    parser.addoption("--shard", default="", help="k/n：只跑 n 份里的第 k 份（按文件分，见 shard_files）")


def pytest_configure(config):
    config.addinivalue_line("markers", "webkit: 在 WebKit（iPad 的 Safari、Mac 应用的窗口）上再跑一遍，见 make webkit")


def pytest_collection_modifyitems(config, items):
    """``--shard 2/3``（或 ``WB_E2E_SHARD=2/3``）：只跑三份里的第二份（CI 把端到端测试分到三台机器上
    并行跑）。按文件分，同一个文件的用例共用一个浏览器（见 browser fixture）。用命令行参数而不只是
    环境变量：CI 在容器里跑 pytest，环境变量要一个个转进去，漏了就每台都跑全部。"""
    spec = config.getoption("--shard") or os.environ.get("WB_E2E_SHARD", "")
    if not spec:
        return
    index, _, count = spec.partition("/")
    index, count = int(index), int(count)
    known = {}
    try:
        known = json.loads(DURATIONS.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        print(f"conftest.pytest_collection_modifyitems：读不到 {DURATIONS.name}，按用例数分：{exc}")
    per_file = {}
    for item in items:
        per_file.setdefault(item.path.name, []).append(item)
    average = (sum(known.values()) / max(1, sum(1 for _ in known))) if known else 1.0
    weights = {name: known.get(name, average) if known else len(tests) for name, tests in per_file.items()}
    assigned = shard_files(weights, count)
    keep = [item for item in items if assigned[item.path.name] == index]
    dropped = [item for item in items if assigned[item.path.name] != index]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = keep
    files = sorted({item.path.name for item in keep})
    print(f"\n分片 {index}/{count}：{len(files)} 个文件，{len(keep)} 个用例")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """用例失败时，把它当时开着的每个页面截一张图（在 close_pages 关掉它们之前）。

    CI 把 test-results/ 作为产物上传。文件名只留字母、数字、- 和 _：产物上传不收
    引号、冒号这类字符。
    """
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed:
        return
    browser = item.funcargs.get("browser")
    if browser is None:
        return
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", item.nodeid).strip("_")[-150:]
    saved, problems = [], []
    for context_index, context in enumerate(browser.contexts):
        for page_index, page in enumerate(context.pages):
            path = SCREENSHOTS / f"{ENGINE}-{name}-{context_index}-{page_index}.png"
            try:
                SCREENSHOTS.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(path), timeout=5000)
                saved.append(str(path))
            except Exception as exc:  # noqa: BLE001 - 截不到图不能盖掉原本的失败
                problems.append(f"{path.name}: {exc}")
    lines = [f"截图：{path}" for path in saved] + [f"截图失败：{problem}" for problem in problems]
    if lines:
        report.sections.append(("失败时的页面", "\n".join(lines)))


@pytest.fixture(scope="module")
def browser():
    """每个测试文件起一个浏览器；每个用例自己开的页面在用例结束时关掉（见 close_pages）。

    不做成整个会话共用：test_extension.py 要另起一个带插件的 Chromium，同一个线程里
    不能同时开着两份 Playwright。
    """
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    with sync_playwright() as pw:
        try:
            if ENGINE == "chromium":
                path = chromium_path()
                instance = pw.chromium.launch(executable_path=path) if path else pw.chromium.launch()
            else:
                instance = getattr(pw, ENGINE).launch()
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - 环境没有浏览器，跳过并写明原因
            pytest.skip(f"没有可用的 {ENGINE}：{exc}")
        yield instance
        instance.close()


@pytest.fixture(autouse=True)
def close_pages(request):
    """每个用例结束时把它开的页面都关掉，用例中途失败也一样，不留给下一个用例。

    所以用例末尾不用再写 ``page.close()``。
    """
    yield
    if "browser" in request.fixturenames:
        for context in list(request.getfixturevalue("browser").contexts):
            try:
                context.close()
            except Exception:  # noqa: BLE001, S110 - 忽略：用例结束时收尾，已经关掉的就算了
                pass


@pytest.fixture
def make_server(tmp_path):
    """起服务端的工厂：``make_server(prepare=..., port=...)``。用例结束时统一停掉。

    同一个用例里起第二个（比如模拟重启）时传同一个 port，数据目录是同一个。
    """
    started = []

    def make(prepare=None, port=None):
        thread = start_server(tmp_path, port=port, prepare=prepare)
        started.append(thread)
        return thread

    yield make
    for thread in reversed(started):
        thread.stop()


@pytest.fixture
def make_gate():
    """页面和服务端之间的闸：``make_gate(port)``，模拟 Mac 退出、睡眠、断网（gate.py）。"""
    gates = []

    def make(port):
        gates.append(Gate(port))
        return gates[-1]

    yield make
    for gate in gates:
        gate.close()


@pytest.fixture
def server(make_server):
    return make_server()
