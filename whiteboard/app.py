"""Mac 端的 pywebview 窗口。

窗口里装的就是 iPad 打开的同一个网页，只是以 ``role=mac`` 载入，
多出白板列表、尺寸 / 背景设置、缩放、导出与描述文件分发。
"""

from __future__ import annotations

import base64
import json
import logging
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import (
    RELEASES_URL,
    __version__,
    appmenu,
    backup,
    capture,
    netinfo,
    pasteboard,
    profile,
    resources,
    sparkle,
    startup,
    titlebar,
    webbundle,
    webhang,
    webpatch,
)
from .config import Config
from .page import HAS_BOARDS, Page, PageError, page_url
from .runner import ServerThread
from .server import list_apps, running_build

log = logging.getLogger(__name__)


# 菜单栏的「检查更新…」交不给 Sparkle 时，在窗口里说一句
UPDATE_MESSAGES = {
    "source": "源码运行时用 git pull 更新",
    "unavailable": "这个版本不支持自动更新",
}

# 启动超过这么多秒还没好（在备份很大的白板库、存储目录正被另一个应用占着），先开窗口说一声
PATIENCE = 1.0


class NativeApi:
    """暴露给网页的本地能力（保存文件、选目录、打开浏览器）。"""

    def __init__(self, config: Config, server: ServerThread):
        self.config = config
        self.server = server
        self.window = None
        self._changing = threading.Lock()  # 换存储目录期间拿着
        self._closing = threading.Lock()  # 管下面两个
        self._closed = False  # 窗口关了
        self._starting: Optional[ServerThread] = None  # 换存储目录时正在启动的
        self._page = Page()
        self._watched = threading.Event()  # 设上了就不用再看新界面有没有卡死
        # 更新全由 Sparkle 负责（打包好的应用才有）；从源码运行时用 git 更新
        self.sparkle = sparkle.Updater(config)
        # 界面补丁跟着「自动检查更新」走，不另设开关
        self._patches = webpatch.Patches(self._current_server, lambda: self.sparkle.checks_automatically)

    # 下划线开头的方法 pywebview 不暴露给网页

    def _current_server(self) -> ServerThread:
        """现在用着的服务端。正在换存储目录时等它换完；谁都不要把返回值留着以后用。"""
        with self._changing:
            return self.server

    # ------------------------------------------------------------------ 信息

    def info(self) -> Dict[str, Any]:
        return {
            "native": True,
            "version": __version__,
            "packaged": resources.is_frozen(),
            "hostname": netinfo.local_hostname(),
            "port": self.server.port,
            "urls": netinfo.candidate_urls(self.server.port),
            "data_dir": str(self.config.data_dir),
            "remote_permissions": self.config.remote_permissions,
            "apps": list_apps(self.config),
            "ipad_home": self.config.ipad_home,
            "log": str(resources.log_path()),
            "releases": RELEASES_URL,
            "updates": self.sparkle.describe(),
        }

    # ------------------------------------------------------------------ 更新

    # 只给菜单栏用

    def _menu_check_update(self) -> None:
        """应用菜单里的「检查更新…」：交给 Sparkle；交不了就在窗口里提示一句。"""
        result = self.check_update_now()
        text = UPDATE_MESSAGES.get(result.get("status", ""))
        if text and self.window is not None:
            self.window.evaluate_js(f"whiteboard.ui.message({json.dumps(text, ensure_ascii=False)})")

    def _menu_feedback(self) -> None:
        """「帮助」菜单里的「提交反馈…」：窗口收在程序坞里时先放出来，再在页面上打开提交窗口。"""
        if self.window is not None:
            self.window.show()
        self._ask_page("app.openFeedback()")

    def _menu_copy_log(self) -> None:
        """「帮助」菜单里的「拷贝最近的日志」：页面坏了也能拷贝，拷贝好了在窗口里说一句。"""
        copied = "true" if self.copy_log() else "false"
        self._ask_page(f"app.sayCopied({copied})")

    def _can_restore(self) -> bool:
        """「恢复上一版界面」能不能点。菜单打开时在主线程上问，不能等：正在换存储目录时先不能点。"""
        return not self._changing.locked() and self.server is not None and self.server.can_restore_interface

    def _menu_restore(self) -> None:
        """「帮助」菜单里的「恢复上一版界面」：服务端退回去，窗口直接重新载入，不靠网页。"""
        try:
            if not self._current_server().restore_interface():
                log.info("app._menu_restore：没有可退回的界面")
        except Exception:  # noqa: BLE001 - 退不回去也不能影响别的
            log.exception("app._menu_restore：没能恢复上一版界面")

    def _interface_switched(self, window: str) -> None:
        """服务端换了界面，在它的线程里调用。``window`` 是拿窗口怎么办（webbundle 的 LEAVE、IF_STUCK、RELOAD）。"""
        if window != webbundle.LEAVE and self.window is not None:
            always = window == webbundle.RELOAD
            threading.Thread(target=self._reload_window, args=(always,), name="reload-window", daemon=True).start()
        self._watch_interface()

    def _reload_window(self, always: bool) -> None:
        try:
            webhang.reload(webhang.view_of(self.window), lambda: self._page.load(self.server.port), always)
        except Exception:  # noqa: BLE001 - 载入不了也不能影响服务端
            log.exception("app._reload_window：没能重新载入窗口")

    def _watch_interface(self) -> None:
        """新界面还没在 Mac 上打开过的话，看着窗口有没有卡死。没有界面包时什么都不做。"""
        self._watched.set()  # 原来在看的那份不用看了
        self._watched = closed = threading.Event()
        server = self.server
        if server.unopened_interface is None or (view := webhang.view_of(self.window)) is None:
            return

        def hung(patch: int, seconds: float) -> None:
            server.give_up_interface(patch, f"Mac 窗口卡住 {seconds:.0f} 秒没有反应")

        def watch() -> None:
            try:
                webhang.watch(view, lambda: server.unopened_interface, hung, closed)
            except Exception:  # noqa: BLE001 - 看不了也不能影响白板；还可以从菜单里退回
                log.exception("app._watch_interface：看不了新界面有没有卡死")

        threading.Thread(target=watch, name="watch-interface", daemon=True).start()

    def _ask_page(self, expression: str) -> None:
        try:
            self._page.ask(f"({expression}, null)")
        except PageError as exc:
            log.warning("app._ask_page：页面没有做 %s：%s", expression, exc)

    # ------------------------------------------------------------------ 日志

    def copy_log(self) -> bool:
        """把最近的日志放进剪贴板。内容向自己的服务端要，和别的设备拷贝到的是同一份。"""
        import urllib.request

        url = f"http://127.0.0.1:{self._current_server().port}/api/feedback/log"
        try:
            # 不走系统设置里的代理
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=15) as response:
                text = response.read().decode("utf-8")
        except (OSError, ValueError) as exc:
            log.error("app.copy_log：取不到日志：%s", exc)
            return False
        return pasteboard.write(text)

    def zoom_window(self) -> bool:
        """双击顶栏空白处：和双击系统标题栏一样，按系统设置放大或最小化窗口（titlebar.py）。"""
        if sys.platform != "darwin" or self.window is None or self.window.native is None:
            return False
        from PyObjCTools import AppHelper

        def run() -> None:
            try:
                titlebar.zoom_on_double_click(self.window.native)
            except Exception:  # noqa: BLE001 - 放大不了就算了，记下来
                log.exception("app.zoom_window：双击顶栏放大窗口失败")

        AppHelper.callAfter(run)
        return True

    def check_update_now(self) -> Dict[str, Any]:
        """「检查更新」：打包好的应用交给 Sparkle，它自己的窗口显示结果。

        从源码运行没有 Sparkle，用 git 更新；打包了却没带上能用的 Sparkle
        （本地构建没嵌入、framework 加载失败）时说清楚原因，让用户去下载页。
        """
        if not resources.is_frozen():
            return {"status": "source", "version": __version__}
        if self.sparkle.check_now():
            return {"status": "sparkle", "version": __version__}
        log.warning("app.check_update_now：Sparkle 不可用：%s", self.sparkle.error or "这个构建没有带 Sparkle")
        return {"status": "unavailable", "version": __version__, "message": self.sparkle.error or ""}

    def set_remote_permission(self, name: str, enabled: bool) -> Optional[Dict[str, bool]]:
        """放开 / 收回别的设备的某一项权限。名字见 config.REMOTE_PERMISSIONS。"""
        try:
            granted = self.config.set_remote_permission(name, enabled)
        except ValueError:
            log.warning("未知的权限名：%s", name)
            return None
        self.config.save()
        log.info("其他设备的 %s 权限：%s", name, "开" if granted[name] else "关")
        try:
            self.server.refresh_permissions()
        except Exception:  # noqa: BLE001 - 设置已经存下，下次连接时照样生效
            log.exception("通知已连接的设备更新权限失败")
        return granted

    def set_ipad_home(self, name: str) -> Optional[str]:
        """设定 iPad 打开时进入的应用；空串是白板本身。返回设定后的值，名字不对返回 None。"""
        name = str(name or "")
        if name and name not in list_apps(self.config):
            log.warning("没有这个应用：%s", name)
            return None
        self.config.ipad_home = name
        self.config.save()
        log.info("iPad 首页：%s", name or "白板")
        return name

    # ------------------------------------------------------------------ 导出

    def save_png(self, data_url: str, suggested: str = "whiteboard.png") -> Optional[str]:
        data = _decode_data_url(data_url)
        if data is None:
            return None
        path = self._ask_save_path(suggested)
        if not path:
            return None
        Path(path).write_bytes(data)
        log.info("已导出 PNG：%s", path)
        return path

    def save_profile(self) -> Optional[str]:
        url = f"http://{netinfo.local_hostname()}:{self.server.port}/"
        path = self._ask_save_path("whiteboard.mobileconfig")
        if not path:
            return None
        Path(path).write_bytes(profile.build_profile(url))
        log.info("已导出描述文件：%s", path)
        return path

    def export_doc(self, board_id: str, options: Optional[Dict[str, Any]] = None) -> Any:
        """导出：服务端出文件，这边负责挑保存位置。

        ``options`` 是导出对话框的选择（POST /api/export/{board} 的请求体：格式、页框、
        选中的页、清晰度）；不给时是文档板原来的整份导出。保存对话框里建议的文件名
        和扩展名来自服务端的 Content-Disposition。

        返回保存后的路径；用户取消返回 None，失败返回 False。
        """
        data_and_name = self._fetch_export(board_id, options)
        if data_and_name is None:
            return False
        data, suggested = data_and_name
        path = self._ask_save_path(suggested)
        if not path:
            return None
        Path(path).write_bytes(data)
        log.info("已导出白板 %s：%s（%.1f KB）", board_id, path, len(data) / 1024)
        return path

    def _fetch_export(self, board_id: str, options: Optional[Dict[str, Any]]):
        """向本机的服务端要导出的文件，返回 ``(内容, 建议的文件名)``；失败记日志并返回 None。"""
        import urllib.error
        import urllib.parse
        import urllib.request

        url = f"http://127.0.0.1:{self.server.port}/api/export/{urllib.parse.quote(board_id)}"
        request = urllib.request.Request(url)
        if options is not None:
            request = urllib.request.Request(
                url,
                data=json.dumps(options).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                disposition = response.headers.get("Content-Disposition", "")
                data = response.read()
        except urllib.error.HTTPError as exc:
            log.error("app._fetch_export 导出失败：%s %s", exc.code, exc.read()[:200].decode("utf-8", "replace"))
            return None
        except OSError as exc:
            log.error("app._fetch_export 导出失败：%s", exc)
            return None

        suggested = "whiteboard.pdf"
        marker = "filename*=UTF-8''"
        if marker in disposition:
            suggested = urllib.parse.unquote(disposition.split(marker, 1)[1].strip('"'))
        return data, suggested

    def _ask_save_path(self, suggested: str) -> Optional[str]:
        import webview

        if self.window is None:
            return str(Path.home() / "Downloads" / suggested)
        result = self.window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory=str(Path.home() / "Downloads"),
            save_filename=suggested,
        )
        if not result:
            return None
        return result if isinstance(result, str) else result[0]

    # -------------------------------------------------------------- 存储目录

    def choose_data_dir(self) -> Optional[str]:
        """换白板存储目录：重启服务端后 iPad 会自动重连。"""
        import webview

        if self.window is None:
            return None
        result = self.window.create_file_dialog(webview.FOLDER_DIALOG, directory=str(self.config.data_dir))
        if not result:
            return None
        new_dir = result if isinstance(result, str) else result[0]
        if str(new_dir) == str(self.config.data_dir):
            return str(new_dir)
        with self._changing:
            return self._change_data_dir(new_dir)

    def _change_data_dir(self, new_dir: str) -> Optional[str]:
        advertise, bonjour = self.server.advertise, self.server.bonjour
        # 停下要先等连接断开，最多两秒：先存一次，这期间退出、断电也不丢刚写的
        if not self.server.try_save("app._change_data_dir：换目录之前"):
            # 现在换过去，没存上的笔迹就丢了
            advice = "请检查当前存储目录所在的磁盘"
            if not self.config.data_dir.is_dir():  # 磁盘拔掉了
                advice = "接好磁盘前退出会丢失没有保存的笔迹"
            self._page.say(f"因白板无法保存没有更换存储目录\n{advice}")
            return None
        self.server.stop()
        messages: List[Any] = []

        def start() -> None:
            server = ServerThread(self.config, advertise=advertise, bonjour=bonjour)
            server.on_interface = self._interface_switched
            self._start_server(server)
            self.server = server
            self._page.load(server.port)
            self._watch_interface()
            for text in messages + server.notices:
                self._page.say(text)

        try:
            # 新目录真的用上了才写进配置
            with self.config.trying_data_dir(new_dir):
                start()
        except backup.BackupCancelled:  # 忽略：等的时候用户关了窗口，应用正在退出
            return None
        except Exception as exc:  # noqa: BLE001 - 新目录用不了就退回原来的，不能让服务端就此停着
            log.warning("app._change_data_dir：在 %s 起不来，退回原来的", new_dir)
            messages.append(startup.explain_unused("app._change_data_dir", Path(new_dir), exc))
        else:
            self.config.data_dir = new_dir
            self.config.last_version = backup.opened_by(self.config.data_dir) or ""
            self.config.save()
            return str(self.config.data_dir)
        try:
            start()
        except backup.BackupCancelled:  # 忽略：同上
            return None
        except Exception as exc:  # noqa: BLE001 - 原来的目录也打不开了，说明原因
            self.window.load_html(_error_page(startup.explain("app._change_data_dir", exc), main=True))
        return None

    def _start_server(self, server: ServerThread) -> None:
        """启动并等到就绪；要等一会儿时先显示说明。窗口关了就停下它，抛 ``BackupCancelled``。"""
        with self._closing:
            if self._closed:
                raise backup.BackupCancelled("窗口已经关了")
            self._starting = server
        try:
            server.begin()
            if not server.ready_within(PATIENCE):
                backing_up = server.backing_up
                self.window.load_html(_waiting_page(backing_up))
                _mention_backup(server, self.window, backing_up)
            server.start()
        except Exception as exc:
            if self._closed:
                raise backup.BackupCancelled("窗口已经关了") from exc
            raise
        finally:
            with self._closing:
                self._starting = None

    def _close(self) -> None:
        """窗口关了：还在启动的服务端停下，不再起新的。"""
        self._watched.set()
        self._patches.stop()
        with self._closing:
            self._closed = True
            starting = self._starting
        if starting is not None:
            starting.stop()
        # 换目录的线程这就收尾；等它把现在用的服务端定下来
        if self._changing.acquire(timeout=10):
            self._changing.release()
        else:
            log.warning("app._close：换存储目录还没有停下，直接退出")

    def open_data_dir(self) -> bool:
        path = self.config.data_dir
        path.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "darwin":
                subprocess.run(["open", str(path)], check=False)
            elif sys.platform.startswith("win"):
                subprocess.run(["explorer", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path)], check=False)
        except OSError as exc:
            log.warning("打开目录失败：%s", exc)
            return False
        return True

    def open_external(self, url: str) -> bool:
        if not url.startswith(("http://", "https://")):
            return False
        return webbrowser.open(url)


class FileOpener:
    """Finder 交给应用的文件（「打开方式」、双击、拖到程序坞图标上）。

    应用由打开文件启动时，文件往往先于网页加载完到达，所以先排队，等网页加载完
    再按顺序打开。每个文件都放进网页当前所在的文件夹，和拖进窗口相同。
    """

    def __init__(self, current_server: Callable[[], ServerThread], page: Page):
        # 每次用的时候再问：换了存储目录就是另一个服务端（033 的 B6）
        self.current_server = current_server
        self.page = page
        self._pending: list = []
        self._ready = False
        self._opening = False  # 同时只有一个线程在打开，文件才按顺序来
        self._lock = threading.Lock()

    def open(self, paths) -> None:
        with self._lock:
            self._pending.extend(str(path) for path in paths)
        self._start()

    def on_loaded(self) -> None:
        with self._lock:
            self._ready = True
        self._start()

    def _start(self) -> None:
        with self._lock:
            if not self._ready or self._opening or not self._pending:
                return
            self._opening = True
        threading.Thread(target=self._flush, name="open-files", daemon=True).start()

    def _flush(self) -> None:
        from .server import OpenFileError  # noqa: WPS433

        while True:
            with self._lock:
                if not self._pending:
                    self._opening = False
                    return
                path = self._pending.pop(0)
            log.info("打开文件：%s", path)
            try:
                self._open(path)
            except OpenFileError as exc:
                log.warning("app.FileOpener 打不开 %s：%s", path, exc)
                self.page.say(f"无法打开 {Path(path).name}")
            except Exception:  # noqa: BLE001 - 一个文件出错不该挡住后面的
                log.exception("打开文件出错：%s", path)
                self.page.say(f"无法打开 {Path(path).name}")

    def _open(self, path: str) -> None:
        from .server import OpenFileError  # noqa: WPS433

        server, folder = self._where()
        try:
            self._open_in(server, path, folder)
        except OpenFileError:
            raise
        except Exception as exc:  # noqa: BLE001 - 不是换目录引起的照样抛出去
            if self.current_server() is server:
                raise
            log.warning("app._open：打开 %s 时换了存储目录，在新的目录里再打开一次：%r", path, exc)
            server, folder = self._where()
            self._open_in(server, path, folder)

    def _open_in(self, server: ServerThread, path: str, folder: str) -> None:
        if Path(path).suffix.lower() != ".pdf" or not self._choose_pages(server, path, folder):
            missing = (server.open_file(path, folder) or {}).get("missing_pictures")
            if missing:
                self.page.say(f"导入的白板缺少 {missing} 张图片")

    def _where(self) -> tuple:
        """现在的服务端，和网页当前所在的文件夹。正在换存储目录时等它换完、新页面准备好。"""
        while True:
            loads = self.page.loads
            server = self.current_server()
            folder = self._folder()
            if loads == self.page.loads:
                return server, folder

    def _choose_pages(self, server: ServerThread, path: str, folder: str) -> bool:
        """多于一页的 PDF：在服务端暂存，让页面弹出导入对话框选页（和拖进窗口一样）。
        交给页面了返回 True；只有一页时返回 False，照旧直接建板。"""
        staged = server.stage_file(path)
        if len(staged.get("pages") or []) <= 1:
            return False
        if self.current_server() is not server:
            raise RuntimeError("暂存之后换了存储目录")
        args = f"{json.dumps(staged, ensure_ascii=False)}, {json.dumps(folder, ensure_ascii=False)}"
        self.page.ask(f"(app.importStaged({args}), null)", HAS_BOARDS)
        return True

    def _folder(self) -> str:
        try:
            folder = self.page.ask("app.ui.dropFolder(app.state.id)", HAS_BOARDS)
        except PageError as exc:
            log.warning("app._folder：问不到网页当前的文件夹，放在最外层：%s", exc)
            return ""
        return folder if isinstance(folder, str) else ""


def install_open_files_handler(callback) -> bool:
    """让 macOS 把「打开文件」事件交给 ``callback(paths)``。

    pywebview 没有这项功能：这里给它的应用代理类补上 ``application:openFiles:``。
    NSApplication 收到打开文件的 Apple Event 时会调用代理的这个方法。
    """
    if sys.platform != "darwin":
        return False
    try:
        import objc  # noqa: WPS433
        from webview.platforms.cocoa import BrowserView  # noqa: WPS433
    except Exception:  # noqa: BLE001 - 版本不对就只是少了这项功能
        log.exception("无法接管打开文件事件")
        return False

    def application_openFiles_(self, app, filenames):  # noqa: N802 - Objective-C 方法名
        try:
            callback([str(name) for name in filenames])
        finally:
            app.replyToOpenOrPrint_(0)  # NSApplicationDelegateReplySuccess

    objc.classAddMethods(
        BrowserView.AppDelegate,
        [objc.selector(application_openFiles_, selector=b"application:openFiles:", signature=b"v@:@@")],
    )
    return True


def _page(title: str, lines: List[str], main: bool) -> str:
    """只有几句话的页面。``main`` 是显示在主窗口里：它没有系统标题栏（window_options），
    上面让出红绿灯那一条，整页都能拖动窗口。"""
    import html

    body = "<body class='pywebview-drag-region'>" if main else "<body>"
    top = titlebar.BAR_HEIGHT if main else 28
    return (
        "<!doctype html><meta charset='utf-8'><style>:root{color-scheme:light dark}"
        f"body{{margin:0;min-height:100vh;box-sizing:border-box;overflow-wrap:anywhere;font:15px -apple-system,sans-serif;"
        f"padding:{top}px 28px 28px;color:#1b1b1f;background:{titlebar.BACKDROP}}}h3{{margin-top:0}}"
        f"@media (prefers-color-scheme:dark){{body{{color:#f2f2f7;background:{titlebar.BACKDROP_DARK}}}}}</style>{body}"
        f"<h3>{html.escape(title)}</h3>" + "".join(f"<p>{html.escape(line)}</p>" for line in lines) + "</body>"
    )


def _waiting_page(backing_up: bool) -> str:
    return _page("正在打开白板…", ["升级后第一次打开要先备份"] if backing_up else [], main=True)


def _mention_backup(server: ServerThread, window: Any, mentioned: bool) -> None:
    """:func:`_waiting_page` 显示出来以后才开始备份的（例如先等了一会儿别的进程），换成备份的说明。"""
    if not mentioned and server.backing_up_after(PATIENCE):
        window.load_html(_waiting_page(True))


def _error_page(message: str, main: bool = False) -> str:
    return _page("白板无法启动", message.splitlines(), main)


def _decode_data_url(data_url: str) -> Optional[bytes]:
    if not isinstance(data_url, str) or "," not in data_url:
        return None
    header, _, payload = data_url.partition(",")
    if "base64" not in header:
        return None
    try:
        return base64.b64decode(payload)
    except ValueError as exc:
        log.warning("app._decode_data_url：网页传来的图片解不开：%s", exc)
        return None


def window_options(port: int, platform: str = sys.platform) -> Dict[str, Any]:
    """主窗口的参数。

    Mac 上不要系统标题栏（frameless）：网页的顶栏就是标题栏，红绿灯摆在它左边（titlebar.py），
    地址里的 window=inset 让页面给红绿灯让出位置。留着系统标题栏的话，pywebview 用 JS 做的
    拖动区域会把窗口往下挪一个标题栏的高度（见 titlebar.py 开头）。easy_drag 关掉：开着时
    点网页里任何地方都会拖动窗口。
    """
    mac = platform == "darwin"
    return {
        "url": page_url(port, platform),
        "width": 1280,
        "height": 860,
        "min_size": (800, 560),
        "background_color": titlebar.backdrop(platform),
        "text_select": False,
        "frameless": mac,
        "easy_drag": False,
    }


def run(
    config: Optional[Config] = None,
    debug: bool = False,
    advertise: Optional[bool] = None,
    bonjour: Optional[bool] = None,
    check: Optional[Path] = None,
) -> None:
    """启动服务端并打开 pywebview 窗口（阻塞直到窗口关闭）。

    给了 ``check`` 时窗口打开后自己看一遍、把结果写进这个目录再关掉（windowcheck）。"""
    import webview

    resources.setup_logging(debug)
    config = config or Config()
    if advertise is None:
        advertise = netinfo.mdns_default()
    server = ServerThread(config, advertise=advertise, bonjour=bonjour)
    server.begin()
    try:
        ready = server.ready_within(PATIENCE)
    except Exception as exc:  # noqa: BLE001 - 不管什么原因，都要让用户看到
        reason = startup.explain("app.run", exc)
        webview.create_window(
            "白板", html=_error_page(reason), width=520, height=300, background_color=titlebar.backdrop()
        )
        webview.start()
        return
    api = NativeApi(config, server)
    server.on_interface = api._interface_switched
    page = api._page
    opener = FileOpener(api._current_server, page)
    install_open_files_handler(opener.open)

    if sys.platform == "darwin":
        # 拖动区域只认直接点在它上面的（顶栏的空白处），点在顶栏里的按钮上不拖窗口
        webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    options = window_options(server.port)
    backing_up = server.backing_up
    if not ready:
        log.info("app.run：%s 秒还没就绪，先开窗口等", PATIENCE)
        del options["url"]
        options["html"] = _waiting_page(backing_up)
    window = webview.create_window("白板", js_api=api, **options)
    titlebar.install(window)
    api.window = window
    capture.window = window
    page.window = window
    api.sparkle.remember_channel()

    def _on_ready() -> None:
        config.save()
        for text in server.notices:
            page.say(text)
        window.events.loaded += page.speak
        window.events.loaded += opener.on_loaded

    def _wait_until_ready() -> None:
        try:
            _mention_backup(server, window, backing_up)
            server.start()
        except backup.BackupCancelled:  # 忽略：等的时候用户关了窗口
            return
        except Exception as exc:  # noqa: BLE001 - 同上
            window.load_html(_error_page(startup.explain("app.run", exc), main=True))
            return
        _on_ready()
        page.load(server.port)

    if ready:
        _on_ready()

    def _on_closing() -> None:
        # 按 Cmd+Q 时这个函数一返回进程就没了，后面的都不会执行；正在换目录的话，等原来的存完
        if not api.server.try_save("app._on_closing：退出之前"):
            api.server.stop()  # 停的时候还会再存一次：可能只是一时存不了

    window.events.closing += _on_closing

    def _on_started() -> None:
        # Sparkle 要在主线程、事件循环跑起来之后创建；start 的回调在别的线程，转一下。
        # 应用菜单也是这时候已经建好了，同样在主线程上改
        try:
            api.sparkle.start_on_main_thread()
            if sys.platform == "darwin":
                from PyObjCTools import AppHelper

                about = appmenu.about_options(__version__, running_build(), RELEASES_URL, str(resources.log_path()))
                AppHelper.callAfter(appmenu.tidy_app_menu, about)
        except Exception:  # noqa: BLE001 - 菜单和更新器出错不能让白板打不开
            log.exception("app._on_started：菜单或更新器没有准备好")
        if not ready:
            _wait_until_ready()
        api._watch_interface()
        if check is None and webpatch.supported():
            api._patches.start()
        if check is not None:
            from . import windowcheck

            windowcheck.run(page, window, check)

    appmenu.gray_out({appmenu.RESTORE: api._can_restore})
    try:
        webview.start(
            _on_started,
            debug=debug,
            localization=appmenu.LOCALIZATION,
            menu=appmenu.build_menu(api._menu_check_update, api._menu_feedback, api._menu_copy_log, api._menu_restore),
        )
    finally:
        capture.window = None
        page.close()
        api._close()
        api.server.try_save("app.run：窗口关闭之后")
        api.server.stop()
        config.save()
