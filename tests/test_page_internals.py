"""端到端测试不直接读页面的内部对象：读内部状态走 tests/e2e/probe.js（tools/page_internals.py）。"""

from __future__ import annotations

import shutil

import pytest

from tools.page_internals import FOLDER, PROBE, compare, count, in_python, in_script, load, main


def test_the_tests_do_not_reach_into_the_page_more_than_the_list_says():
    more, fewer = compare(count(), load())
    assert not more, (
        f"这些文件里直接读 whiteboard.* 的地方比清单多了（现在的数）：{more}。读内部状态走 tests/e2e/probe.js 的"
        " __t，没有合适的函数就在那里按用意加一个；能看页面显示或发出的请求的，就不读内部。"
        "是哪几行：python3 tools/page_internals.py <文件名>"
    )
    assert not fewer, f"这些文件里比清单少了（现在的数）：{fewer}。把清单改小：python3 tools/page_internals.py --write"


@pytest.fixture
def folder(tmp_path):
    """整个 tests/e2e 的一份拷贝，往里加、减引用。"""
    copy = tmp_path / "e2e"
    shutil.copytree(FOLDER, copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


@pytest.mark.parametrize(
    "line",
    [
        'page.evaluate("() => whiteboard.state.strokes.length")',
        "page.wait_for_function(\"() => window.whiteboard?.net.status === 'online'\")",
        'READ = f"() => [{name}, whiteboard.viewport.x]"',
        'page.add_init_script("""\n  const { state } = whiteboard;\n""")',
        "page.evaluate(\"() => window['whiteboard'].undo()\")",
    ],
)
def test_one_more_reference_is_caught(folder, line):
    path = folder / "test_text.py"
    path.write_text(path.read_text("utf-8") + "\n\n" + line + "\n", "utf-8")
    more, fewer = compare(count(folder), load())
    assert list(more) == ["test_text.py"] and not fewer
    assert more["test_text.py"] == load().get("test_text.py", 0) + 1


def test_a_new_file_starts_with_nothing_allowed(folder):
    (folder / "test_new.py").write_text('def test_x(page):\n    page.evaluate("() => whiteboard.undo()")\n', "utf-8")
    (folder / "helper.js").write_text("window.x = () => whiteboard.undo();\n", "utf-8")
    assert compare(count(folder), load()) == ({"helper.js": 1, "test_new.py": 1}, {})


def test_fewer_references_ask_for_a_smaller_list(folder):
    name, number = next(iter(load().items()))
    (folder / name).write_text("", "utf-8")
    assert number > 0 and compare(count(folder), load()) == ({}, {name: 0})


def test_only_page_scripts_count_not_python_code_or_prose():
    source = '''"""看 ``whiteboard.state`` 的说明不算。"""
from whiteboard import inkpdf
from whiteboard.config import Config
import whiteboard.server


def test_x(page, monkeypatch):
    """whiteboard.ui 写在 docstring 里也不算。"""
    # whiteboard.net 写在注释里也不算
    monkeypatch.setattr("whiteboard.netinfo.is_local_request", lambda request: False)
    whiteboard.server.start()
    app_constant("whiteboard/web/static/js/pkpicker.js", "GAP")
    page.evaluate("() => localStorage.getItem('whiteboard.tool')")
    page.evaluate("() => whiteboardShell.hello({})")
    page.evaluate("() => webkit.messageHandlers.whiteboard.postMessage(1)")
    page.add_init_script("window.webkit = { messageHandlers: { whiteboard: {} } };")
    page.goto("http://127.0.0.1/whiteboard.zip")
'''
    assert in_python(source) == []


def test_every_spelling_in_a_script_counts():
    assert len(in_script("const w = window.whiteboard; w.undo();")) == 1
    assert len(in_script("whiteboard.tool = { ...whiteboard.tool, tool: 'pen' };")) == 2
    assert len(in_script("f(whiteboard); const { net } = whiteboard;")) == 2
    assert in_script("// whiteboard.a\n/* whiteboard.b\n */\nwhiteboard.c") == [3]


def test_the_probe_itself_is_the_one_place_that_may():
    assert PROBE not in count() and "whiteboard" in (FOLDER / PROBE).read_text("utf-8")


def test_the_command_rewrites_the_list_and_names_the_lines(folder, capsys):
    path = folder / "test_new.py"
    path.write_text('X = "() => whiteboard.undo()"\n', "utf-8")
    assert main(["test_new.py"], folder) == 0
    assert capsys.readouterr().out == 'test_new.py:1: X = "() => whiteboard.undo()"\n'
    assert main(["--write"], folder) == 0
    assert load(folder) == {**load(), "test_new.py": 1}
