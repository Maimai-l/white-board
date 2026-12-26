"""启动：起不来时窗口里写着原因，慢的时候先开窗口；换了存储目录以后处处用新的服务端
（docs/backlog/033-silent-data-loss.md 的 A4、A15、B6）。

窗口用假的 pywebview 代替，其余都是真的：真的服务端、真的端口、真的文件。真窗口在发版检查表里看。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
import urllib.request
from pathlib import Path

import pytest

import run as run_py
from fake_page import FakePage
from test_backup import full_disk, running, upgrades
from test_runner import busy, draw, drawn_in
from whiteboard import app, backup, capture, page, runner, startup
from whiteboard import server as server_module
from whiteboard.config import Config
from whiteboard.runner import ServerThread

ROOT = Path(__file__).resolve().parents[1]
PATHS = os.pathsep.join([str(ROOT), str(ROOT / "packages" / "inksync")])


class Event:
    def __init__(self):
        self.handlers = []
        self.flag = threading.Event()

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def set(self):
        """和 pywebview 一样：有一个处理函数返回 False 就是取消（关窗口时不关）。"""
        self.flag.set()
        return any([handler() is False for handler in list(self.handlers)])

    def wait(self, timeout=None):
        return self.flag.wait(timeout)


class Window:
    """记下打开过的地址、页面和脚本；``changed`` 在每次变化时通知。"""

    def __init__(self, title, options):
        self.options = options
        self.native = None
        self.shown = []  # 依次显示过的地址或 HTML
        self.page = FakePage()
        self.messages = self.page.messages
        self.answer = None  # 下一次选文件夹对话框的结果
        self.events = types.SimpleNamespace(loaded=Event(), closing=Event())
        self.changed = threading.Condition()

    def _show(self, content):
        with self.changed:
            self.shown.append(content)
            self.page.load()
            self.changed.notify_all()
        self.events.loaded.set()

    load_url = _show

    def load_html(self, html, base_uri=""):
        self._show(html)

    def evaluate_js(self, script):
        with self.changed:
            try:
                return self.page.evaluate(script)
            finally:
                self.changed.notify_all()

    def create_file_dialog(self, *args, **kwargs):
        return self.answer

    def until(self, ready, what):
        with self.changed:
            assert self.changed.wait_for(ready, 20), f"等不到：{what}；显示过 {self.shown}，消息 {self.messages}"


@pytest.fixture
def desktop(monkeypatch):
    """假的 pywebview。``desktop.use(window)`` 是用户在窗口打开期间做的事，做完就关窗口。"""
    module = types.ModuleType("webview")
    module.windows, module.settings = [], {}
    module.SAVE_DIALOG, module.FOLDER_DIALOG = 30, 20
    module.use = lambda window: None

    def create_window(title, **options):
        module.windows.append(Window(title, options))
        return module.windows[-1]

    def start(started=None, **options):
        window = module.windows[-1]
        window._show(window.options.get("html") or window.options["url"])
        background = threading.Thread(target=started or (lambda: None))
        background.start()
        module.use(window)
        window.events.closing.set()
        background.join(20)

    module.create_window, module.start = create_window, start
    menu = types.ModuleType("webview.menu")
    menu.Menu = menu.MenuAction = lambda *args: args
    monkeypatch.setattr(app.titlebar, "install", lambda window: None)  # 红绿灯只有真窗口才有
    monkeypatch.setitem(sys.modules, "webview", module)
    monkeypatch.setitem(sys.modules, "webview.menu", menu)
    return module


def make_config(tmp_path, port, name="data"):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / name
    config.port = port
    return config


def boards(url):
    base = url.split("/?")[0]
    with urllib.request.urlopen(f"{base}/api/boards", timeout=10) as response:
        return json.loads(response.read())["boards"]


def start_app(config):
    app.run(config, advertise=False, bonjour=False)


def test_the_main_window_can_be_captured_while_it_is_open(tmp_path, desktop):
    """反馈里附的截图截的是主窗口（capture.py）。"""
    seen = []
    desktop.use = lambda window: seen.append(capture.window is window)
    start_app(make_config(tmp_path, 8508))
    assert seen == [True] and capture.window is None


# ------------------------------------------------------------------ 起不来


def only_window(desktop):
    assert len(desktop.windows) == 1
    return desktop.windows[0].shown[-1]


def test_an_unusable_storage_folder_is_explained_in_a_window(tmp_path, desktop, caplog):
    """存储目录在没接上的外置盘里（这里是同名的文件）：窗口里说是哪个目录、能怎么办。"""
    (tmp_path / "disk").write_text("不是文件夹", "utf-8")
    config = make_config(tmp_path, 8501, "disk/白板")
    start_app(config)
    page = only_window(desktop)
    assert "白板无法启动" in page and "接好磁盘或检查权限后重新打开白板" in page
    assert str(config.data_dir) in page
    assert "startup.storage_error" in caplog.text


def test_a_storage_folder_without_permission_to_write_is_explained(tmp_path, desktop, monkeypatch):
    config = make_config(tmp_path, 8502)

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(config.data_dir / "boards"))

    monkeypatch.setattr(runner, "create_app", refuse)
    start_app(config)
    assert "检查权限" in only_window(desktop)


def test_no_free_port_is_explained_in_a_window(tmp_path, desktop, monkeypatch):
    monkeypatch.setattr(runner, "PORT_ATTEMPTS", 2)
    port = 8521
    with socket.create_server(("0.0.0.0", port)), socket.create_server(("0.0.0.0", port + 1)):
        start_app(make_config(tmp_path, port))
    page = only_window(desktop)
    assert f"端口 {port} 到 {port + 1} 都被占用" in page and "退出占用它们的应用后重新打开白板" in page


def test_an_unexpected_failure_points_to_the_log(tmp_path, desktop, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise KeyError("想不到的错")

    monkeypatch.setattr(runner, "create_app", broken)
    start_app(make_config(tmp_path, 8504))
    page = only_window(desktop)
    assert "启动时出错" in page and "详细信息见日志" in page and "Whiteboard.log" in page
    assert "想不到的错" not in page and "想不到的错" in caplog.text


def test_the_command_line_explains_a_failure_instead_of_crashing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_py, "Config", lambda: Config(path=tmp_path / "config.json"))
    (tmp_path / "disk").write_text("不是文件夹", "utf-8")
    code = run_py.main(["--headless", "--no-mdns", "--port", "8505", "--data-dir", str(tmp_path / "disk" / "白板")])
    assert code == 1
    assert "接好磁盘或检查权限后重新打开白板" in capsys.readouterr().err


class Busy(RuntimeError):
    """和 inksync.dirlock.StorageBusyError 一样：说明就是给用户看的两行。"""


def test_a_storage_folder_in_use_by_another_instance_is_explained(tmp_path, desktop, monkeypatch):
    """另一个白板正开着这个目录：说明原因就退出，备份也没有做。"""

    def acquire(root):
        raise Busy("这些白板正在别处打开\n先退出另一个窗口或另一台电脑上的白板再重新打开")

    lock = types.SimpleNamespace(acquire=acquire, StorageBusyError=Busy)
    monkeypatch.setattr(startup, "dirlock", lock)
    config = make_config(tmp_path, 8506)
    (config.data_dir / "boards").mkdir(parents=True)
    (config.data_dir / "boards" / "abc.wbz").write_bytes(b"x")
    start_app(config)
    page = only_window(desktop)
    assert "<p>这些白板正在别处打开</p>" in page and "<p>先退出另一个窗口" in page
    assert not (config.data_dir / "backups").exists()


def test_a_second_process_on_the_same_folder_explains_itself(tmp_path, monkeypatch, capsys):
    """真的起第二个进程占着目录。"""
    folder = tmp_path / "data"
    folder.mkdir()
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; from pathlib import Path; from inksync import dirlock\n"
            "lock = dirlock.acquire(Path(sys.argv[1])); print('held', flush=True); sys.stdin.read()",
            str(folder),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": PATHS},
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        monkeypatch.setattr(run_py, "Config", lambda: Config(path=tmp_path / "config.json"))
        assert run_py.main(["--headless", "--no-mdns", "--port", "8507", "--data-dir", str(folder)]) == 1
        assert "这些白板正在别处打开" in capsys.readouterr().err
    finally:
        holder.stdin.close()
        holder.wait(10)


# ------------------------------------------------------------------ 启动得慢


def slow_backup(monkeypatch, outcome=None):
    """备份停住，直到返回的事件被触发；``outcome`` 是之后抛出的异常。"""
    go = threading.Event()

    def wait(config, version, tell, cancelled):
        assert go.wait(20)
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(backup, "backup_if_upgraded", wait)
    monkeypatch.setattr(app, "PATIENCE", 0.05)
    return go


def test_a_long_backup_shows_a_window_first_and_then_the_boards(tmp_path, desktop, monkeypatch):
    go = slow_backup(monkeypatch)

    def use(window):
        assert "正在打开白板…" in window.shown[0]
        window.until(lambda: "升级后第一次打开要先备份" in window.shown[-1], "备份的说明")
        go.set()
        window.until(lambda: window.shown[-1].startswith("http"), "白板的页面")
        assert boards(window.shown[-1])

    desktop.use = use
    start_app(make_config(tmp_path, 8511))
    assert len(desktop.windows) == 1


@pytest.mark.parametrize("when", ["刚打开", "换目录"])
def test_a_backup_that_starts_after_the_window_opened_is_mentioned(tmp_path, desktop, monkeypatch, when):
    """窗口先写着「正在打开白板…」（例如在等别的进程放开目录），这时才开始备份：说明要跟着换。"""
    held, real = threading.Event(), startup.open_data_dir

    def open_late(data_dir):
        assert data_dir.name != "旧库" or held.wait(20)
        return real(data_dir)

    monkeypatch.setattr(startup, "open_data_dir", open_late)
    go = slow_backup_of("旧库", monkeypatch)
    if when == "刚打开":
        monkeypatch.setattr(app, "PATIENCE", 0.05)
    config = make_config(tmp_path, 8532, "旧库" if when == "刚打开" else "data")

    def use(window):
        thread = changing(window, tmp_path / "旧库") if when == "换目录" else None
        window.until(lambda: "正在打开白板…" in window.shown[-1], "窗口")
        assert "备份" not in window.shown[-1]
        held.set()
        window.until(lambda: "升级后第一次打开要先备份" in window.shown[-1], "备份的说明")
        go.set()
        window.until(lambda: window.shown[-1].startswith("http"), "白板的页面")
        assert boards(window.shown[-1])
        if thread is not None:
            thread.join(20)

    desktop.use = use
    start_app(config)


def test_a_slow_start_without_a_backup_does_not_mention_one(tmp_path, desktop, monkeypatch):
    held, real = threading.Event(), startup.open_data_dir

    def open_late(data_dir):
        assert held.wait(20)
        return real(data_dir)

    monkeypatch.setattr(startup, "open_data_dir", open_late)
    monkeypatch.setattr(app, "PATIENCE", 0.5)

    def use(window):
        held.set()
        window.until(lambda: window.shown[-1].startswith("http"), "白板的页面")
        assert not [page for page in window.shown if "备份" in page]

    desktop.use = use
    start_app(make_config(tmp_path, 8533))


def test_a_broken_menu_does_not_keep_the_boards_from_opening(tmp_path, desktop, monkeypatch, caplog):
    """窗口先开着等的时候，菜单或更新器出错只影响它们自己。"""
    go = slow_backup(monkeypatch)

    def broken(self):
        raise RuntimeError("菜单坏了")

    monkeypatch.setattr(app.sparkle.Updater, "start_on_main_thread", broken)

    def use(window):
        go.set()
        window.until(lambda: window.shown[-1].startswith("http"), "白板的页面")

    desktop.use = use
    start_app(make_config(tmp_path, 8523))
    assert "菜单坏了" in caplog.text


def test_a_failure_after_a_long_backup_is_explained_in_the_same_window(tmp_path, desktop, monkeypatch):
    go = slow_backup(monkeypatch, backup.BackupError("升级前无法备份白板\n第二行", ""))

    def use(window):
        go.set()
        window.until(lambda: "白板无法启动" in window.shown[-1], "失败的说明")

    desktop.use = use
    start_app(make_config(tmp_path, 8512))
    assert "升级前无法备份白板" in only_window(desktop)


def test_a_skipped_backup_is_mentioned_once_the_page_is_there(tmp_path, desktop, monkeypatch):
    def skip(config, version, tell, cancelled):
        tell("因磁盘空间不足没有备份白板")

    monkeypatch.setattr(backup, "backup_if_upgraded", skip)
    desktop.use = lambda window: window.until(lambda: window.messages, "没有备份的消息")
    start_app(make_config(tmp_path, 8513))
    assert desktop.windows[0].messages == ["因磁盘空间不足没有备份白板"]


# ------------------------------------------------------------------ 换存储目录


@pytest.fixture
def finder(monkeypatch):
    """访达把文件交给应用时调用的函数。"""
    box = []
    monkeypatch.setattr(app, "install_open_files_handler", lambda callback: box.append(callback) or True)
    return lambda *paths: box[0]([str(path) for path in paths])


def a_picture(folder):
    image = pytest.importorskip("PIL.Image")
    path = folder / "照片.png"
    image.new("RGB", (40, 30), (200, 200, 200)).save(path)
    return path


def has_board(url, name):
    return any(meta["name"] == name for meta in boards(url))


def test_files_from_finder_open_after_changing_the_storage_folder(tmp_path, desktop, finder):
    config = make_config(tmp_path, 8514)
    picture = a_picture(tmp_path)

    def use(window):
        window.answer = [str(tmp_path / "新目录")]
        assert window.options["js_api"].choose_data_dir() == str(tmp_path / "新目录")
        finder(picture)
        wait_for_open_files()
        assert window.messages == []
        assert has_board(window.shown[-1], "照片")

    desktop.use = use
    start_app(config)
    assert list((tmp_path / "新目录" / "docs").glob("*.png"))
    assert not list((tmp_path / "data" / "docs").glob("*.png"))


def test_the_previous_storage_folder_is_let_go(tmp_path, desktop):
    """换走以后原来的目录不再开着：索引收好了，别的应用可以打开它。"""
    leftover = tmp_path / "data" / "index.sqlite-wal"

    def use(window):
        assert leftover.exists()
        window.answer = [str(tmp_path / "新目录")]
        window.options["js_api"].choose_data_dir()
        assert not leftover.exists()

    desktop.use = use
    start_app(make_config(tmp_path, 8519))


def test_a_file_opened_while_the_storage_folder_changes_goes_to_the_new_one(tmp_path, desktop, finder, monkeypatch):
    picture = a_picture(tmp_path)
    real_start = ServerThread.start

    def use(window):
        def start(server, *args, **kwargs):
            finder(picture)  # 旧的已经停了，新的还没起来
            return real_start(server, *args, **kwargs)

        monkeypatch.setattr(ServerThread, "start", start)
        window.answer = [str(tmp_path / "新目录")]
        window.options["js_api"].choose_data_dir()
        wait_for_open_files()
        assert has_board(window.shown[-1], "照片")

    desktop.use = use
    start_app(make_config(tmp_path, 8515))


def test_a_folder_that_cannot_be_used_keeps_the_old_one_and_says_so(tmp_path, desktop, finder):
    (tmp_path / "file").write_text("不是文件夹", "utf-8")
    picture = a_picture(tmp_path)

    def use(window):
        window.answer = [str(tmp_path / "file")]
        assert window.options["js_api"].choose_data_dir() is None
        window.until(lambda: window.messages, "目录打不开的说明")
        assert window.messages == [["无法使用这个目录", str(tmp_path / "file"), "仍在使用原来的目录"]]
        finder(picture)
        wait_for_open_files()
        assert has_board(window.shown[-1], "照片")

    desktop.use = use
    config = make_config(tmp_path, 8516)
    start_app(config)
    assert Config(path=config.path).data_dir == tmp_path / "data"


@pytest.mark.parametrize(
    "failure, said",
    [
        (OSError(28, "No space left on device"), ["这个目录所在的磁盘已满", "{目录}", "仍在使用原来的目录"]),
        (RuntimeError("没想到的错误"), ["无法使用这个目录", "{目录}", "仍在使用原来的目录"]),
        ("被占用", ["这些白板正在别处打开", "仍在使用原来的目录"]),
        ("放不下", ["这个目录所在的磁盘需要 27 MB 可用空间", "仍在使用原来的目录"]),
    ],
    ids=["磁盘满了", "没想到的", "被占用", "转换前放不下备份"],
)
def test_the_reason_a_folder_was_not_changed_says_the_old_one_is_still_used(
    tmp_path, desktop, monkeypatch, failure, said
):
    folder, real, free = tmp_path / "新目录", backup.backup_if_upgraded, shutil.disk_usage
    (folder / "boards").mkdir(parents=True)

    def fail(config, *args):
        if config.data_dir != folder:
            return real(config, *args)
        if failure == "被占用":
            raise startup.dirlock.StorageBusyError(folder, {})
        if failure != "放不下":
            raise failure
        (folder / "index.json").write_text("{}")
        (folder / "boards" / "a.wbz").write_bytes(b"x")
        monkeypatch.setattr(backup, "_clone", lambda source, target: False)
        monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: free(path)._replace(free=1_000_000))
        return real(config, *args)

    monkeypatch.setattr(backup, "backup_if_upgraded", fail)

    def use(window):
        window.answer = [str(folder)]
        assert window.options["js_api"].choose_data_dir() is None
        window.until(lambda: window.messages, "没有更换的说明")
        assert window.messages == [[line.replace("{目录}", str(folder)) for line in said]]
        assert boards(window.shown[-1])

    desktop.use = use
    start_app(make_config(tmp_path, 8537))


def test_the_page_keeps_room_for_the_window_buttons_after_changing_the_folder(tmp_path, desktop, monkeypatch):
    """Mac 窗口的地址里有 window=inset；换目录后重新载入的地址以前没带，红绿灯盖在顶栏上。

    地址要和原来的完全一样，不然 WKWebView 里新页面连不上（见 page.py）。"""
    address = page.page_url
    monkeypatch.setattr(page, "page_url", lambda port: address(port, "darwin"))

    def use(window):
        window.answer = [str(tmp_path / "新目录")]
        window.options["js_api"].choose_data_dir()
        assert window.shown[-1].endswith("/?role=mac&window=inset")

    desktop.use = use
    start_app(make_config(tmp_path, 8517))


def test_files_go_to_the_folder_on_screen_while_the_page_is_still_loading(tmp_path, desktop, finder, monkeypatch):
    """换目录后页面正在重新载入时交来的文件，等页面能用了问到文件夹再打开；连续换两次也一样。"""
    picture = a_picture(tmp_path)
    opened, open_file = [], ServerThread.open_file

    def record(server, path, folder=""):
        opened.append((Path(path).name, folder))
        return open_file(server, path, folder)

    monkeypatch.setattr(ServerThread, "open_file", record)

    def use(window):
        window.page.folder = "课件"
        for name in ("第二个", "第三个"):
            window.answer = [str(tmp_path / name)]
            window.options["js_api"].choose_data_dir()
        finder(picture, tmp_path / "没有.png")
        wait_for_open_files()
        assert opened == [("照片.png", "课件"), ("没有.png", "课件")]
        assert has_board(window.shown[-1], "照片")
        window.until(lambda: window.messages, "打不开的消息")
        assert window.messages == ["无法打开 没有.png"]

    desktop.use = use
    start_app(make_config(tmp_path, 8524))


def slow_backup_of(name, monkeypatch):
    """打开 ``name`` 这个目录时备份停住，直到返回的事件被触发或者要停下。"""
    go, real = threading.Event(), backup.backup_if_upgraded

    def wait(config, version, tell, cancelled):
        while config.data_dir.name == name and not go.wait(0.02):
            if cancelled():
                raise backup.BackupCancelled("要退出")
        return real(config, version, tell, cancelled)

    monkeypatch.setattr(backup, "backup_if_upgraded", wait)
    monkeypatch.setattr(app, "PATIENCE", 20)  # 第一次打开等到服务端真的好了
    real_change = app.NativeApi.choose_data_dir

    def change(api):
        app.PATIENCE = 0.05  # 换目录时很快就说正在备份
        return real_change(api)

    monkeypatch.setattr(app.NativeApi, "choose_data_dir", change)
    return go


def changing(window, folder):
    """用户在对话框里选了 ``folder``；换目录在另一个线程里进行。"""
    window.answer = [str(folder)]
    thread = threading.Thread(target=window.options["js_api"].choose_data_dir)
    thread.start()
    return thread


def test_changing_to_a_folder_that_needs_a_backup_says_what_is_going_on(tmp_path, desktop, monkeypatch):
    go = slow_backup_of("旧库", monkeypatch)
    config = make_config(tmp_path, 8525)

    def use(window):
        thread = changing(window, tmp_path / "旧库")
        window.until(lambda: "升级后第一次打开要先备份" in window.shown[-1], "备份的说明")
        assert Config(path=config.path).data_dir == tmp_path / "data"  # 还没确认能用，不写进配置
        go.set()
        thread.join(20)
        assert boards(window.shown[-1])

    desktop.use = use
    start_app(config)
    assert Config(path=config.path).data_dir == tmp_path / "旧库"


def an_older_library(tmp_path, port):
    """1.3.0 用过的存储目录：那时不在里面记是哪一版打开的。"""
    config = make_config(tmp_path / "别处", port, "旧库")
    with running(config):
        pass
    (config.data_dir / backup.OPENED_BY).unlink()
    return config.data_dir


def test_changing_to_a_folder_whose_backup_does_not_fit_says_so(tmp_path, desktop, monkeypatch):
    """换到以前的白板库，磁盘放不下升级备份：照样打开，说明没有备份、要多少空间。"""
    library = an_older_library(tmp_path, 8533)
    full_disk(monkeypatch)

    def use(window):
        changing(window, library).join(20)
        window.until(lambda: window.messages, "没有备份的消息")
        assert window.messages == [["因磁盘空间不足没有备份白板", "需要 27 MB 可用空间"]]
        assert boards(window.shown[-1])

    desktop.use = use
    config = make_config(tmp_path, 8533)
    start_app(config)
    assert Config(path=config.path).data_dir == library


def test_a_folder_that_was_not_backed_up_when_chosen_is_backed_up_at_the_next_start(tmp_path, desktop, monkeypatch):
    """换过去的时候没备份成；腾出空间，下次打开应用时补上。"""
    library = an_older_library(tmp_path, 8534)
    config = make_config(tmp_path, 8534)
    desktop.use = lambda window: changing(window, library).join(20)
    with monkeypatch.context() as full:
        full_disk(full)
        start_app(config)
    config = Config(path=config.path)
    assert config.data_dir == library and upgrades(config) == []

    desktop.use = lambda window: None
    start_app(config)
    assert len(upgrades(config)) == 1


def test_closing_the_window_while_changing_the_folder_stops_the_backup(tmp_path, desktop, monkeypatch):
    slow_backup_of("旧库", monkeypatch)
    config, threads = make_config(tmp_path, 8526), []
    before = threading.enumerate()

    def use(window):
        threads.append(changing(window, tmp_path / "旧库"))
        window.until(lambda: "升级后第一次打开要先备份" in window.shown[-1], "备份的说明")

    desktop.use = use
    start_app(config)
    threads[0].join(20)
    assert not threads[0].is_alive()
    assert not [t for t in threading.enumerate() if t.name == "whiteboard-server" and t not in before]
    assert Config(path=config.path).data_dir == tmp_path / "data"
    assert "升级后第一次打开要先备份" in desktop.windows[0].shown[-1]  # 也没有再打开原来的


@pytest.mark.parametrize("wait", [False, True], ids=["马上退出", "停的途中退出"])
@pytest.mark.parametrize("folder", ["新目录", "旧库"], ids=["正常的目录", "要备份很久的目录"])
def test_quitting_while_changing_the_folder_keeps_the_last_strokes(tmp_path, desktop, monkeypatch, wait, folder):
    """写完立刻换目录，再按 Cmd+Q：退出前的那个函数一返回进程就没了，这时笔迹已经在文件里。"""
    slow_backup_of("旧库", monkeypatch)
    config, threads, copy = make_config(tmp_path, 8531), [], tmp_path / "copy"

    def use(window):
        old = window.options["js_api"].server
        threads.append(busy(old))
        draw(old)
        threads.append(changing(window, tmp_path / folder))
        assert old._stopping.wait(10)
        while wait and not old._closed:
            time.sleep(0.01)

        def process_ends():
            shutil.copytree(tmp_path / "data", copy, ignore=shutil.ignore_patterns(".lock"))

        window.events.closing += process_ends

    desktop.use = use
    start_app(config)
    threads[1].join(20)
    threads[0].close()
    assert drawn_in(copy) == ["last"]


def disk_full(monkeypatch):
    """白板文件写不进去；返回恢复正常的函数。"""
    from inksync.storage import FileStorage

    real, full = FileStorage.write_file, [True]

    def write(self, *args, **kwargs):
        if full:
            raise OSError(28, "No space left on device")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(FileStorage, "write_file", write)
    return full.clear


def test_strokes_that_cannot_be_saved_keep_the_folder_and_say_so(tmp_path, desktop, monkeypatch, caplog):
    """现在换走，没存上的笔迹就丢了：留在原来的目录，说明原因；能存了再换，笔迹都在。"""
    config = make_config(tmp_path, 8534)
    monkeypatch.setattr(app, "PATIENCE", 20)

    def use(window):
        api = window.options["js_api"]
        old, back_to_normal = api.server, disk_full(monkeypatch)
        draw(old)
        window.answer = [str(tmp_path / "新目录")]
        assert api.choose_data_dir() is None
        window.until(lambda: window.messages, "没有更换的说明")
        assert window.messages == [["因白板无法保存没有更换存储目录", "请检查当前存储目录所在的磁盘"]]
        assert api.server is old and boards(window.shown[-1])
        assert Config(path=config.path).data_dir == tmp_path / "data"
        assert "No space left on device" in caplog.text
        back_to_normal()
        assert api.choose_data_dir() == str(tmp_path / "新目录")

    desktop.use = use
    start_app(config)
    assert drawn_in(tmp_path / "data") == ["last"]


def test_unplugging_the_disk_says_that_quitting_loses_the_strokes(tmp_path, desktop, monkeypatch):
    """白板库所在的磁盘拔掉了，还有没存上的笔迹：接好就能存上，退出就丢了。"""
    config, away = make_config(tmp_path, 8539), tmp_path / "拔掉的"
    monkeypatch.setattr(app, "PATIENCE", 20)

    def use(window):
        api, plug_in = window.options["js_api"], disk_full(monkeypatch)
        draw(api.server)
        (tmp_path / "data").rename(away)
        window.answer = [str(tmp_path / "新目录")]
        assert api.choose_data_dir() is None
        window.until(lambda: window.messages, "没有更换的说明")
        assert window.messages == [["因白板无法保存没有更换存储目录", "接好磁盘前退出会丢失没有保存的笔迹"]]
        away.rename(tmp_path / "data")
        plug_in()

    desktop.use = use
    start_app(config)
    assert drawn_in(tmp_path / "data") == ["last"]


def test_a_read_only_board_does_not_keep_the_folder(tmp_path, desktop, monkeypatch):
    """只读的白板本来就不写回去，不能因为它说存不了、不让换目录。"""
    config = make_config(tmp_path, 8540)
    monkeypatch.setattr(app, "PATIENCE", 20)

    def use(window):
        api, back_to_normal = window.options["js_api"], disk_full(monkeypatch)
        draw(api.server)
        core = api.server.app[server_module.HUB_KEY].core
        for board_id in core.loaded():
            core.runtime(board_id).problem = {"reason": "newer"}
        assert [board_id for board_id in core.loaded() if core.runtime(board_id).dirty]
        back_to_normal()
        window.answer = [str(tmp_path / "新目录")]
        assert api.choose_data_dir() == str(tmp_path / "新目录")

    desktop.use = use
    start_app(config)


async def cannot_save(*args):
    raise OSError(5, "Input/output error")


def test_an_error_while_saving_does_not_skip_the_rest_of_quitting(tmp_path, desktop, monkeypatch, caplog):
    config, servers = make_config(tmp_path, 8535), []

    def use(window):
        servers.append(window.options["js_api"].server)
        monkeypatch.setattr(runner, "_call_save", cannot_save)
        config.last_version = "没有存过的"

    desktop.use = use
    start_app(config)
    assert not servers[0]._thread.is_alive()
    assert Config(path=config.path).last_version == "没有存过的"
    assert "Input/output error" in caplog.text


def test_quitting_with_strokes_that_cannot_be_saved_asks_first(tmp_path, desktop, monkeypatch):
    """磁盘满，写的只在内存里：先问用户，取消就不退出；腾出地方再退出时不再问，写的都在。"""
    config, copy, asked = make_config(tmp_path, 8541), tmp_path / "copy", []

    def ask(reason):
        asked.append(reason)
        return False

    monkeypatch.setattr(app.unsaved, "may_quit", ask)

    def use(window):
        back_to_normal = disk_full(monkeypatch)
        server = window.options["js_api"].server
        draw(server)
        assert window.events.closing.set()  # 没有退出
        assert asked == ["full"]
        assert server._thread.is_alive() and boards(window.shown[-1])
        back_to_normal()
        assert not window.events.closing.set()
        shutil.copytree(tmp_path / "data", copy, ignore=shutil.ignore_patterns(".lock"))
        assert asked == ["full"]

    desktop.use = use
    start_app(config)
    assert drawn_in(copy) == ["last"]


def test_quitting_asks_when_the_disk_does_not_answer(tmp_path, desktop, monkeypatch):
    """网络盘没有响应，等不到存完：不知道存上没有，也要先问。"""
    config, asked = make_config(tmp_path, 8543), []

    async def no_answer(*args):
        raise TimeoutError("磁盘没有响应")

    def use(window):
        server = window.options["js_api"].server
        with monkeypatch.context() as patch:
            patch.setattr(runner, "_call_save", no_answer)
            patch.setattr(app.unsaved, "may_quit", lambda reason: asked.append(reason) or False)
            assert window.events.closing.set()
        assert len(asked) == 1 and server._thread.is_alive()

    desktop.use = use
    start_app(config)


def test_the_question_says_the_disk_is_full_for_boards_of_other_apps(tmp_path, desktop, monkeypatch):
    """没存上的是 apps/ 下应用的白板：一样说磁盘空间不足。"""
    (tmp_path / "data" / "apps" / "demo").mkdir(parents=True)
    (tmp_path / "data" / "apps" / "demo" / "index.html").write_text("demo")
    config, asked = make_config(tmp_path, 8544), []

    def use(window):
        server = window.options["js_api"].server

        async def board():
            space = server.app[server_module.SPACES_KEY].get("demo")
            await space.create_board("b1")
            back_to_normal = disk_full(monkeypatch)
            await space.edit_meta("b1", {"name": "新名字"})
            return back_to_normal

        back_to_normal = server.run_coroutine(board()).result(10)
        monkeypatch.setattr(app.unsaved, "may_quit", lambda reason: asked.append(reason) or False)
        assert window.events.closing.set()
        assert asked == ["full"]
        back_to_normal()

    desktop.use = use
    start_app(config)


def test_quitting_anyway_closes_the_app(tmp_path, desktop, monkeypatch):
    """磁盘一直满，用户仍要退出：关得掉。"""
    config, asked = make_config(tmp_path, 8542), []
    monkeypatch.setattr(app.unsaved, "may_quit", lambda reason: asked.append(reason) or True)
    servers = []

    def use(window):
        disk_full(monkeypatch)
        servers.append(window.options["js_api"].server)
        draw(servers[0])
        assert not window.events.closing.set()
        assert not servers[0]._thread or not servers[0]._thread.is_alive()

    desktop.use = use
    start_app(config)
    assert asked[0] == "full"


def test_quitting_saves_once_more_when_saving_failed(tmp_path, desktop, monkeypatch):
    """按 Cmd+Q 时 closing 的处理函数一返回进程就没了，后面的收尾都不执行：要在那之前再存一次。"""
    config, copy = make_config(tmp_path, 8538), tmp_path / "copy"

    def use(window):
        monkeypatch.setattr(runner, "_call_save", cannot_save)
        draw(window.options["js_api"].server)

        def process_ends():
            shutil.copytree(tmp_path / "data", copy, ignore=shutil.ignore_patterns(".lock"))

        window.events.closing += process_ends

    monkeypatch.setattr(app, "PATIENCE", 20)
    desktop.use = use
    start_app(config)
    assert drawn_in(copy) == ["last"]


def test_the_command_line_stops_the_server_when_saving_fails(tmp_path, monkeypatch, capsys, caplog):
    monkeypatch.setattr(run_py, "Config", lambda: Config(path=tmp_path / "config.json"))
    monkeypatch.setattr(runner, "_call_save", cannot_save)
    stopped, real, sleep = [], ServerThread.stop, time.sleep

    def stop(self, *args, **kwargs):
        real(self, *args, **kwargs)
        stopped.append(not self._thread.is_alive())

    def ctrl_c(seconds):
        if threading.current_thread() is threading.main_thread() and seconds == 1:
            raise KeyboardInterrupt
        sleep(seconds)

    monkeypatch.setattr(ServerThread, "stop", stop)
    monkeypatch.setattr(time, "sleep", ctrl_c)
    assert run_py.main(["--headless", "--no-mdns", "--port", "8536", "--data-dir", str(tmp_path / "data")]) == 0
    assert stopped == [True]
    assert "Input/output error" in caplog.text


def test_a_folder_from_the_command_line_stays_out_of_the_config(tmp_path, desktop):
    """--data-dir 只管这一次；换目录没换成，退回时也不能把它写进配置。"""
    saved = make_config(tmp_path, 8527, "真正的白板库")
    saved.save()
    config = Config(path=saved.path)
    config.set_runtime(data_dir=tmp_path / "临时")
    (tmp_path / "file").write_text("不是文件夹", "utf-8")

    def use(window):
        changing(window, tmp_path / "file").join(20)
        assert config.data_dir == tmp_path / "临时"

    desktop.use = use
    start_app(config)
    assert Config(path=saved.path).data_dir == tmp_path / "真正的白板库"


def test_a_file_being_opened_when_the_folder_changes_opens_in_the_new_one(tmp_path, desktop, finder, monkeypatch):
    """正在旧服务端里打开的那个不用等到超时，马上在新的里再打开一次。"""
    picture = a_picture(tmp_path)
    real, began, stuck = server_module.open_local_file, threading.Event(), asyncio.Event

    async def slow(hub, path, folder=""):
        if not began.is_set():
            began.set()
            await stuck().wait()
        return await real(hub, path, folder)

    monkeypatch.setattr(server_module, "open_local_file", slow)

    def use(window):
        finder(picture)
        assert began.wait(20)
        changing(window, tmp_path / "新目录").join(20)
        wait_for_open_files()  # 最多 20 秒，超时是 120 秒
        assert has_board(window.shown[-1], "照片")
        assert window.messages == []

    desktop.use = use
    start_app(make_config(tmp_path, 8528))


# ------------------------------------------------------------------ 命令行


def test_the_command_line_says_it_is_backing_up_and_stops_on_ctrl_c(tmp_path):
    folder = tmp_path / "data"
    (folder / "boards").mkdir(parents=True)
    for i in range(3):
        (folder / "boards" / f"b{i}.wbz").write_bytes(b"x")
    script = tmp_path / "slow.py"
    script.write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        "import run\n"
        "from whiteboard import backup\n"
        "from whiteboard.config import Config\n"
        "run.Config = lambda: Config(path=Path(sys.argv[1]))\n"
        "def wait(config, version, tell, cancelled):\n"
        "    while not cancelled():\n"
        "        time.sleep(0.02)\n"
        "    raise backup.BackupCancelled('要退出')\n"
        "backup.backup_if_upgraded = wait\n"
        "sys.exit(run.main(['--headless', '--no-mdns', '--port', '8529', '--data-dir', sys.argv[2]]))\n",
        "utf-8",
    )
    process = subprocess.Popen(
        [sys.executable, "-u", str(script), str(tmp_path / "config.json"), str(folder)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": PATHS, "XDG_DATA_HOME": str(tmp_path / "home"), "HOME": str(tmp_path)},
    )
    try:
        seen = ""
        while "正在备份白板…" not in seen:
            line = process.stdout.readline()
            assert line, process.stderr.read()
            seen += line
        process.send_signal(signal.SIGINT)
        out, err = process.communicate(timeout=20)
    finally:
        process.kill()
        process.wait(10)
    assert "正在停止…" in out
    assert "Traceback" not in out + err
    assert process.returncode == 130


# ------------------------------------------------------------------ 等页面准备好


class Loading:
    """只有一个页面的窗口，``page`` 载入后要问几次才准备好。"""

    def __init__(self, late):
        self.page = FakePage(late=late)
        self.asked = threading.Event()
        self.shown = []

    def load_url(self, url):
        self.shown.append(url)
        self.page.load()

    def evaluate_js(self, script):
        self.asked.set()
        return self.page.evaluate(script)


def wait_for_messages():
    for thread in [t for t in threading.enumerate() if t.name == "page-messages"]:
        thread.join(20)
        assert not thread.is_alive()


def test_a_message_waits_for_the_next_load_when_the_page_never_gets_ready(monkeypatch, caplog):
    monkeypatch.setattr(page, "LIMIT", 0.05)
    monkeypatch.setattr(page, "STEP", 0.01)
    mac = page.Page()
    mac.window = window = Loading(late=10**9)
    mac.say("第一条")
    mac.say(["第二条", "第二行"])
    wait_for_messages()
    assert window.page.messages == []
    assert "page._say_all" in caplog.text and "第一条" in caplog.text

    window.page.late = 0
    mac.load(8848)
    wait_for_messages()
    assert window.page.messages == ["第一条", ["第二条", "第二行"]]


def test_a_message_is_shown_once_on_the_last_page_when_loading_twice():
    mac = page.Page()
    mac.window = window = Loading(late=10**9)
    mac.load(8848)
    mac.say("退回原来的目录")
    assert window.asked.wait(20)
    window.page.late = 2
    mac.load(8848)
    mac.speak()  # 两次 loaded 事件
    mac.speak()
    wait_for_messages()
    assert window.page.messages == ["退回原来的目录"]
    assert len(window.shown) == 2


def test_nothing_is_asked_of_the_page_that_is_about_to_go(monkeypatch):
    """换页面时，上一个页面可能还在回答：比这次载入早的不算准备好。"""
    monkeypatch.setattr(page, "LIMIT", 0.05)
    monkeypatch.setattr(page, "STEP", 0.01)
    mac = page.Page()
    mac.window = Loading(late=0)
    mac.window.load_url = lambda url: None  # 新页面还没来
    mac.window.page.origin -= 1000
    mac.load(8848)
    with pytest.raises(page.PageError):
        mac.ask("app.ui.dropFolder(app.state.id)")


def test_waiting_ends_when_the_window_closes():
    mac = page.Page()
    mac.window = window = Loading(late=10**9)
    mac.say("来不及说的")
    assert window.asked.wait(20)
    mac.close()
    wait_for_messages()


def wait_for_open_files():
    """等 FileOpener 的后台线程做完。"""
    for thread in [t for t in threading.enumerate() if t.name == "open-files"]:
        thread.join(20)
        assert not thread.is_alive()
