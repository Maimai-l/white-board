"""新加的菜单、面板、对话框、页面要在 tests/e2e/test_ui_*.py 里摆出来检查过（tools/ui_surfaces.py）。"""

from __future__ import annotations

import shutil

import pytest

from tools.ui_surfaces import APP, compare, in_python, in_script, load, looks, surfaces, unseen


def test_every_surface_is_shown_in_the_ui_state_tests():
    missing, stale = compare(surfaces(), load())
    assert not missing, (
        f"界面上多了这些入口，还没有摆出来检查过：{missing}。在 tests/e2e/test_ui_states.py（平常的内容）或"
        " test_ui_hard.py（很长的名字、很多项）里把它打开、check 一下，再登记到 tests/e2e/ui_surfaces.json："
        "look 是那个状态的名字，shows 是那时屏幕上看得见的东西；用户看不到的写 why"
    )
    assert not stale, f"这些入口已经不在了，从 tests/e2e/ui_surfaces.json 里去掉：{stale}"


def test_the_listed_states_are_still_in_the_tests():
    gone = unseen(load(), looks())
    assert not gone, f"登记的状态在 tests/e2e/test_ui_*.py 里已经没有了：{gone}"


def changed(app):
    """和现在的源码比，多出来的和不见了的。"""
    return compare(surfaces(app), dict.fromkeys(surfaces(), {}))


@pytest.fixture
def app(tmp_path):
    copy = tmp_path / "whiteboard"
    shutil.copytree(APP, copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


@pytest.mark.parametrize(
    "name, code, found",
    [
        ("ui-dialogs.js", "export function penMenu(at) {\n  showMenu([], at);\n}\n", "ui-dialogs.js：penMenu 菜单"),
        ("new.js", 'function ask(ui) {\n  ui.confirm("trash", "删除", () => {});\n}\n', "new.js：ask 确认框"),
        ("new.js", "function banner() {\n  document.body.append(node);\n}\n", "new.js：banner 一层"),
        ("new.js", "function open() {\n  new ShareDialog(this).open();\n}\n", "new.js：open 对话框 Share"),
        (
            "ui-settings.js",
            'function x(kind) {\n  if (kind === "help") return this.help();\n}\n',
            "ui-settings.js：x 面板 help",
        ),
    ],
)
def test_a_new_surface_is_caught(app, name, code, found):
    path = app / "web" / "static" / "js" / name
    before = path.read_text("utf-8") if path.exists() else ""
    path.write_text(before + "\n" + code, "utf-8")
    assert changed(app) == ([found], [])


def test_a_new_page_is_caught(app):
    (app / "about.py").write_text('def about_page():\n    return "<!DOCTYPE html><p>x</p>"\n', "utf-8")
    (app / "web" / "help.html").write_text("<!doctype html>", "utf-8")
    assert sorted(changed(app)[0]) == ["about.py：about_page 页面", "help.html：页面"]


def test_a_removed_surface_asks_to_shorten_the_list(app):
    (app / "web" / "static" / "js" / "mac-strip.js").write_text("", "utf-8")
    assert changed(app) == ([], ["mac-strip.js：sizeMenu 菜单"])


def test_the_same_kind_twice_in_one_function_is_two_surfaces_and_comments_do_not_count():
    source = """
  // showMenu(没用)
  boardMenu(at) {
    /* showMenu( */
    if (touch) showMenu(items, at);
    else showMenu(more, at);
  }
"""
    assert in_script(source) == ["boardMenu 菜单", "boardMenu 菜单 #2"]
    assert in_python('x = 1\ndef page():\n    return f"""<!DOCTYPE html>"""\n') == ["page"]


def test_a_state_that_is_no_longer_visited_is_caught(tmp_path):
    (tmp_path / "test_ui_x.py").write_text('tour("menu")\ncheck(page, f"{size_name}-zoom")\n', "utf-8")
    listed = {
        "a": {"look": "mac-min-hard-menu"},
        "b": {"look": "mac-zoom"},
        "c": {"look": "mac-min-hard-submenu"},
        "d": {"why": "看不到"},
    }
    assert unseen(listed, looks(tmp_path)) == ["c"]
