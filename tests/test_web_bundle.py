"""界面包装不装得上、换到一半断了怎么样、升级以后还算不算（whiteboard/webbundle.py，docs/backlog/045-web-hotfix.md）。

换上以后页面怎么样，在 tests/e2e/test_web_bundle.py 里用浏览器看。
"""

from __future__ import annotations

import asyncio
import errno
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from nacl.signing import SigningKey

import web_bundle
from e2e.support import start_server
from web_bundle import APP, INDEX, PAD, install, make, sign, titled, zipped
from whiteboard import __version__, app, webbundle, websign
from whiteboard.server import WATCH_KEY, WEB_KEY

pytestmark = pytest.mark.usefixtures("web_key")
FOLDER = webbundle.FOLDER


@pytest.fixture
def start(tmp_path):
    """起服务端；再起一次就是重新打开应用，配置目录是同一个。"""
    started = []

    def run():
        for server in started:
            server.stop()
        started.append(start_server(tmp_path))
        return started[-1]

    yield run
    for server in started:
        server.stop()


def get(server, path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{server.port}{path}", timeout=20) as response:
        return response.read().decode("utf-8")


def title(server):
    return get(server, "/").split("<title>")[1].split("</title>")[0]


def build(server):
    return json.loads(get(server, "/api/info"))["build"]


def marked(name):
    """两个目录各有一个文件写着 ``name``，首页标题也是。"""
    return {
        **titled(name),
        APP: lambda text: f"// {name}\n{text}",
        PAD: lambda text: f"// {name}\n{text}",
    }


# ---------------------------------------------------------------- 装得上的


def test_without_a_bundle_nothing_is_written_or_changed(start, tmp_path):
    server = start()
    assert title(server) == "白板"
    assert get(server, "/static/js/app.js") == (web_bundle.ROOT / APP).read_text("utf-8")
    assert not (tmp_path / FOLDER).exists()


@pytest.mark.parametrize("pack", [lambda folder: folder, zipped], ids=["目录", "zip"])
def test_both_folders_and_the_build_change_together_and_stay(start, tmp_path, pack):
    """两个目录、构建号一起换；重新打开应用还是它；删掉那个目录就是出厂的。"""
    server = start()
    before = build(server)
    assert install(server, pack(make(tmp_path / "one", 3, marked("白版")))) == 3
    for _ in range(2):
        assert title(server) == "白版" and build(server) == f"{before}+3"
        assert f'data-build="{before}+3"' in get(server, "/")
        assert f'BUILD = "{before}+3"' in get(server, "/inksync/version.js")
        assert get(server, "/static/js/app.js").startswith("// 白版\n")
        assert get(server, "/inksync/pad.js").startswith("// 白版\n")
        server = start()
    shutil.rmtree(tmp_path / FOLDER)
    server = start()
    assert title(server) == "白板" and build(server) == before


def test_the_folder_removed_while_running(start, tmp_path):
    """正用着那个目录就没了：马上用出厂的，不是一堆 404。"""
    server = start()
    install(server, make(tmp_path / "one", 1, marked("白版")))
    shutil.rmtree(tmp_path / FOLDER)
    assert get(server, "/static/js/app.js") == (web_bundle.ROOT / APP).read_text("utf-8")
    assert title(server) == "白板" and "+1" not in build(server)


def test_every_request_gets_one_set(start, tmp_path, monkeypatch):
    """一边换来换去，一边同时向两个目录要文件：看到新的以后，不会再看到旧的，两边都是。"""
    monkeypatch.setattr(webbundle, "QUIET_LIMIT", 0.2)  # 一直有人在要文件，不用等它停
    server = start()
    names = {"出厂": 0, **{f"第{n}版": n for n in range(1, 6)}}
    paths = ("/static/js/app.js", "/inksync/pad.js", "/")
    bundles = [make(tmp_path / str(n), n, marked(f"第{n}版")) for n in range(1, 6)]
    done = []

    def which(path):
        text = get(server, path)
        if path == "/":
            name = text.split("<title>")[1].split("</title>")[0]
            return names["出厂" if name == "白板" else name]
        first = text.split("\n", 1)[0].removeprefix("// ")
        return names.get(first, 0)

    def ask(index):
        seen = []
        while not done:
            seen.append(which(paths[(index + len(seen)) % len(paths)]))
        return seen

    with ThreadPoolExecutor(4) as pool:
        asking = [pool.submit(ask, index) for index in range(4)]
        try:
            for bundle in bundles:
                install(server, bundle)
        finally:
            done.append(1)
        for seen in (task.result(30) for task in asking):
            assert seen == sorted(seen) and len(seen) > 5
    assert [which(path) for path in paths] == [5, 5, 5]


def test_only_the_last_two_are_kept(start, tmp_path):
    server = start()
    for patch in (1, 2, 5):
        install(server, make(tmp_path / f"b{patch}", patch, titled(f"第{patch}版")))
    assert sorted(path.name for path in (tmp_path / FOLDER).iterdir()) == ["2", "5", "state.json"]


# ---------------------------------------------------------------- 不装的


def changed_byte(folder):
    path = folder / PAD
    data = bytearray(path.read_bytes())
    data[100] ^= 1
    path.write_bytes(data)


def edited_manifest(**changes):
    def edit(folder):
        path = folder / "manifest.json"
        manifest = json.loads(path.read_text("utf-8"))
        manifest.update(changes)
        path.write_text(json.dumps(manifest), "utf-8")
        sign(folder)

    return edit


def manifest_text(text):
    def edit(folder):
        (folder / "manifest.json").write_text(text, "utf-8")
        sign(folder)

    return edit


def signed_again(key):
    def edit(folder):
        sign(folder, key)

    return edit


def another_patch_number(folder):
    """清单改了，签名还是原来的。"""
    path = folder / "manifest.json"
    path.write_text(path.read_text("utf-8").replace('"patch": 2', '"patch": 3'), "utf-8")


def listed(name, data=b"x"):
    """文件在，清单里也写着它，SHA-256 都对。"""

    def edit(folder):
        import hashlib

        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
        manifest["files"][name] = hashlib.sha256(data).hexdigest()
        (folder / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        sign(folder)
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    return edit


def linked(folder):
    path = folder / APP
    path.unlink()
    path.symlink_to(web_bundle.ROOT / APP)


REFUSED = {
    "改了一个字节": (changed_byte, "内容和清单对不上"),
    "少一个文件": (lambda folder: (folder / PAD).unlink(), "文件和清单对不上"),
    "清单里没有的文件": (lambda folder: (folder / "whiteboard/web/more.js").write_text("x"), "文件和清单对不上"),
    "混进一个 .py": (listed("whiteboard/web/static/js/evil.py"), "不该有这种文件"),
    "两处以外的文件": (listed("whiteboard/server.js"), "不是界面的文件"),
    "路径里有 ..": (listed("whiteboard/web/../../outside.js"), "不是界面的文件"),
    "只差大小写": (listed("whiteboard/web/INDEX.html"), "只差大小写"),
    "目录名只差大小写": (listed("whiteboard/web/Static/more.js"), "只差大小写"),
    "没有签名": (lambda folder: (folder / "manifest.sig").unlink(), "没有签名"),
    "换一把钥匙签的": (signed_again(SigningKey.generate()), "签名不对"),
    "签名是空的": (lambda folder: (folder / "manifest.sig").write_bytes(b""), "签名不对"),
    "签名不是 base64": (lambda folder: (folder / "manifest.sig").write_bytes(b"\xff" * 64), "签名不对"),
    "改了清单没有重新签": (another_patch_number, "签名不对"),
    "清单嵌套极深": (manifest_text("[" * 200_000), "不是 JSON"),
    "符号链接": (linked, "不是普通文件"),
    "给别的版本的": (edited_manifest(app="1.0.0"), "是给 '1.0.0' 的"),
    "格式不认识": (edited_manifest(format=2), "格式不认识"),
    "补丁号不是数": (edited_manifest(patch="3"), "补丁号不对"),
    "没有清单": (lambda folder: (folder / "manifest.json").unlink(), "没有 manifest.json"),
    "清单坏了": (manifest_text("{"), "不是 JSON"),
    "首页不是文字": (listed(INDEX, b"\xff\xfe"), "不是 UTF-8"),
}


@pytest.mark.parametrize("spoil, why", REFUSED.values(), ids=REFUSED)
def test_what_does_not_add_up_is_not_installed(start, tmp_path, caplog, spoil, why):
    """有一点不对就不装，用着的那份不动，原因写进日志。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    folder = make(tmp_path / "two", 2, titled("第二版"))
    spoil(folder)
    before = sorted(path.relative_to(tmp_path) for path in (tmp_path / FOLDER).rglob("*"))
    with pytest.raises(webbundle.BundleError, match=why):
        install(server, folder)
    assert title(server) == "第一版"
    assert sorted(path.relative_to(tmp_path) for path in (tmp_path / FOLDER).rglob("*")) == before
    assert any(why in record.getMessage() for record in caplog.records)
    assert not (tmp_path / "outside.js").exists() or folder.parent == tmp_path


def test_a_zip_that_does_not_add_up(start, tmp_path):
    """zip 里可以有重名的、指到外面去的，也可以整个是坏的。"""
    import zipfile

    server = start()
    good = zipped(make(tmp_path / "one", 1))
    for number, (name, data) in enumerate({"../evil.js": "x", "/evil.js": "x", INDEX: "又一份"}.items()):
        path = tmp_path / f"{number}.zip"
        shutil.copy(good, path)
        with zipfile.ZipFile(path, "a") as archive, pytest.warns() if name == INDEX else _nothing():
            archive.writestr(name, data)
        with pytest.raises(webbundle.BundleError, match="对不上"):
            install(server, path)
    cut = tmp_path / "cut.zip"
    cut.write_bytes(good.read_bytes()[:-2000])
    bent = tmp_path / "bent.zip"
    data = bytearray(good.read_bytes())
    data[len(data) // 2] ^= 0xFF
    bent.write_bytes(data)
    for path in (cut, bent, tmp_path / "nothing.zip"):
        with pytest.raises(webbundle.BundleError):
            install(server, path)
    assert title(server) == "白板" and not (tmp_path / FOLDER).exists()


def _nothing():
    import contextlib

    return contextlib.nullcontext()


def test_patch_numbers_only_grow(start, tmp_path):
    """旧清单（缓存里的）不会把界面换回去；退回过的号不再用，重新打开应用也一样。"""
    server = start()
    three, four = make(tmp_path / "3", 3, titled("第三版")), make(tmp_path / "4", 4, titled("第四版"))
    install(server, three)
    for again in (three, make(tmp_path / "2", 2)):
        with pytest.raises(webbundle.BundleError, match="不比用过的 3 新"):
            install(server, again)
    install(server, four)
    assert server.restore_interface() and title(server) == "第三版"
    server = start()
    assert title(server) == "第三版"
    with pytest.raises(webbundle.BundleError, match="补丁 4 退回过"):
        install(server, four)
    install(server, make(tmp_path / "5", 5, titled("第五版")))
    assert title(server) == "第五版"


# ---------------------------------------------------------------- 写到一半


def test_a_power_cut_at_any_step_leaves_one_whole_interface(start, tmp_path, web_key):
    """装到每一步都断一次电（进程当场没了），重新打开：断在最后一步之前都是旧的那份，之后是新的，没有坏的。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    server.stop()
    kept = tmp_path / "kept"
    shutil.copytree(tmp_path / FOLDER, kept)
    two = make(tmp_path / "two", 2, titled("第二版"))
    script = textwrap.dedent("""
        import os, sys
        from pathlib import Path
        sys.path[:0] = [sys.argv[1]]
        from whiteboard import resources, webbundle, websign
        left = int(sys.argv[4])

        def counted(work):
            def step(*args, **kwargs):
                global left
                left -= 1
                if left < 0:
                    if work is os.fsync:  # 断电时最后写的只有一半到了盘上
                        os.ftruncate(args[0], os.fstat(args[0]).st_size // 2) if FILES(args[0]) else None
                    os._exit(9)
                return work(*args, **kwargs)
            return step

        import stat
        FILES = lambda fd: stat.S_ISREG(os.fstat(fd).st_mode)
        os.fsync, os.replace = counted(os.fsync), counted(os.replace)
        resources.update_key = lambda: Path(sys.argv[5])
        files = webbundle.WebFiles(Path(sys.argv[2]), "x", websign.verify)
        assert files.current.patch == 1
        files._unpack(Path(sys.argv[3]))
        print(int(sys.argv[4]) - left)
    """)

    def cut_after(steps):
        shutil.rmtree(tmp_path / FOLDER)
        shutil.copytree(kept, tmp_path / FOLDER)
        command = [sys.executable, "-c", script, str(web_bundle.ROOT), str(tmp_path / FOLDER), str(two), str(steps)]
        command.append(str(web_key))
        return subprocess.run(command, capture_output=True, text=True)

    whole = cut_after(10_000)
    assert whole.returncode == 0, whole.stderr
    steps = int(whole.stdout)
    ends = {}
    # 前面都是一个个文件，断在哪个都一样，挑几个；最后几步是目录、改名、state.json，每一步都试
    for step in [0, 1, 40, *range(steps - 12, steps)]:
        assert cut_after(step).returncode == 9
        files = webbundle.WebFiles(tmp_path / FOLDER, "x", websign.verify)
        ends[step] = files.current.patch
        assert f"<title>第{'一二'[files.current.patch - 1]}版" in files.page("index.html").read_text("utf-8")
    # 最后两步：state.json 改名，然后让改名落盘
    assert [step for step, patch in ends.items() if patch == 2] == [steps - 1]
    # 断过的下一次照样装得上，剩下的临时目录也清掉
    cut_after(steps - 5)
    server = start()
    install(server, two)
    assert title(server) == "第二版"
    assert sorted(path.name for path in (tmp_path / FOLDER).iterdir()) == ["1", "2", "state.json"]


@pytest.mark.parametrize("room", [0, 30, 200])
def test_a_full_disk_leaves_the_old_one(start, tmp_path, monkeypatch, room):
    """写到第 ``room`` 个文件磁盘满了（200：文件都写下了，``state.json`` 写不下）。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    two = make(tmp_path / "two", 2, titled("第二版"))
    write, count = webbundle._write, []

    def full(path, data):
        count.append(1)
        if len(count) > room or path.parent == tmp_path / FOLDER:
            path.write_bytes(data[: len(data) // 2])
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        write(path, data)

    monkeypatch.setattr(webbundle, "_write", full)
    with pytest.raises(webbundle.BundleError, match="No space left"):
        install(server, two)
    assert title(server) == "第一版"
    monkeypatch.undo()
    assert title(start()) == "第一版"


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="root 不受只读限制")
def test_a_read_only_folder_by_permission(start, tmp_path):
    server = start()
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(webbundle.BundleError):
            install(server, make(tmp_path / "data" / "one", 1))
    finally:
        tmp_path.chmod(0o700)
    assert title(server) == "白板"


def test_going_back_works_on_a_read_only_disk(start, tmp_path, monkeypatch, caplog):
    """记不下来也要退回去；日志里说清楚下次打开还是原来那份。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))

    def refuse(_path, _data):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(webbundle, "_write", refuse)
    assert server.restore_interface()
    assert title(server) == "白板"
    assert any("没有记下来" in record.getMessage() for record in caplog.records)


# ---------------------------------------------------------------- 重新打开应用


def test_another_version_of_the_app_starts_over(start, tmp_path, monkeypatch):
    """升级以后用新版本自带的界面，旧的包删掉，补丁号重新数。"""
    server = start()
    install(server, make(tmp_path / "one", 7, titled("第七版")))
    from whiteboard import server as server_module

    real = webbundle.WebFiles
    monkeypatch.setattr(
        server_module, "WebFiles", lambda root, build, verify: real(root, build, verify, version="9.9.9")
    )
    server = start()
    assert title(server) == "白板" and not (tmp_path / FOLDER).exists()
    install(server, make(tmp_path / "new", 1, titled("新一版"), app="9.9.9"))
    assert title(server) == "新一版"


def test_a_bundle_spoiled_on_disk_is_not_used(start, tmp_path):
    """盘上的坏了：用上一份；上一份也坏了，用出厂的。"""
    server = start()
    for patch in (1, 2):
        install(server, make(tmp_path / f"b{patch}", patch, titled(f"第{patch}版")))
    changed_byte(tmp_path / FOLDER / "2")
    server = start()
    assert title(server) == "第1版"
    (tmp_path / FOLDER / "1" / "manifest.json").unlink()
    server = start()
    assert title(server) == "白板" and not server.can_restore_interface


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", "{}", '{"format": 1, "app": "%s", "active": 3}' % __version__, "\x00" * 50],
)
def test_a_spoiled_state_file_never_stops_the_app(start, tmp_path, text):
    (tmp_path / FOLDER).mkdir()
    (tmp_path / FOLDER / "state.json").write_text(text, "utf-8")
    server = start()
    assert title(server) == "白板"
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    assert title(server) == "第一版"


# ---------------------------------------------------------------- 看守报来的


def opened(server, query="?role=mac", address=None):
    """打开首页，返回看守的编号和构建号。``address`` 是局域网里的哪台设备。"""
    text = call(server, "GET", f"/{query}", address=address)[1]
    return json.loads(re.search(r"\}\)\((\{.*?\})\);", text)[1]) if "/api/web/watch" in text else None


def call(server, method, path, body=None, address=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=20)
    headers = {"X-Forwarded-For": address} if address else {}
    connection.request(method, path, body, headers)
    response = connection.getresponse()
    return response.status, response.read().decode("utf-8")


@pytest.fixture
def lan(monkeypatch):
    """带着 X-Forwarded-For 的请求算是从那个地址来的：测试里只有一台机器。"""
    from aiohttp import web

    remote = property(lambda request: request.headers.get("X-Forwarded-For") or "127.0.0.1")
    monkeypatch.setattr(web.Request, "remote", remote, raising=False)


def say(server, setup, address=None, **report):
    """像看守那样报一次，返回服务端叫它做什么。"""
    body = {"key": setup["key"], "build": setup["build"], "idle": 0, "stuck": 0, "waited": 0, "page": {}, **report}
    status, text = call(server, "POST", "/api/web/watch", json.dumps(body), address)
    assert status == 200
    return json.loads(text)["next"]


def age(server, seconds=1000):
    """所有打开着的页面都已经开了这么久。"""
    for pages in server.app[WATCH_KEY]._pages.values():
        for page in pages.values():
            page.at -= seconds


WINDOW = "?role=mac&window=inset"
BROKEN = {"idle": 60, "page": {"error": "x", "before": "以前的"}}


def test_a_made_up_page_changes_nothing(start, tmp_path, lan):
    """局域网里随便谁发请求：不能让 Mac 不再看着新界面，不能让补丁作废，不能让 Mac 窗口重新载入。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    asked = []
    server.on_interface = asked.append
    mac = opened(server, WINDOW)
    for address in (None, "192.168.1.9"):
        fake = {"key": "made-up", "build": mac["build"]}
        for report in ({"page": {"up": True}}, {**BROKEN, "kind": "mac"}, {"idle": 1e9, "stuck": 1e9, "waited": 1e9}):
            say(server, fake, address, **report)
            age(server)
            # 应用重启以前打开的页面也是这样：起来了就不用再报，不能一直报下去
            assert say(server, fake, address, **report) == (
                "stop" if "page" in report and "up" in report["page"] else "go"
            )
    assert title(server) == "第一版" and server.unopened_interface == 1 and not asked


def test_a_page_cannot_say_it_waited_longer_than_it_was_open(start, tmp_path):
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    assert say(server, opened(server, WINDOW), idle=9999, stuck=9999, waited=9999) == "go"
    assert title(server) == "第一版"


def test_opening_many_pages_does_not_push_out_the_others(start, tmp_path, lan):
    """一台设备打开几百次、许多地址各开一次：Mac 窗口的计时还在，坏的界面照样退回。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    mac = opened(server, WINDOW)
    for number in range(100):
        opened(server, address=f"10.0.0.{number}")
        opened(server)  # 本机的浏览器
    age(server)
    assert say(server, mac, **BROKEN) == "reload"
    assert title(server) == "白板"


@pytest.mark.parametrize(
    "query, address", [("?role=ipad", "192.168.1.9"), (WINDOW, "192.168.1.9"), ("?role=mac", "192.168.1.9"), ("", None)]
)
def test_only_the_window_of_the_app_is_the_mac(start, tmp_path, lan, query, address):
    """iPad、别的电脑、这台 Mac 上的浏览器打开成功了，都不算 Mac 窗口打开过。"""
    server = start()
    install(server, make(tmp_path / "one", 1))
    assert say(server, opened(server, query, address), address, page={"up": True}) == "stop"
    assert server.unopened_interface == 1 and opened(server, WINDOW)
    assert say(server, opened(server, WINDOW), page={"up": True}) == "stop"
    assert server.unopened_interface is None and opened(server, WINDOW) is None
    assert opened(server, query, address)  # 别的设备起来过没有，由它自己记着


def test_a_browser_that_never_worked_does_not_take_the_patch_away(start, tmp_path, lan, caplog):
    """太旧的浏览器，换哪一份都打不开：不退回。以前打开过白板的设备打不开，才退回。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    old, ipad = (opened(server, "?role=ipad", f"192.168.1.{number}") for number in (8, 9))
    age(server)
    assert say(server, old, "192.168.1.8", idle=60, page={"error": "看不懂\nWARNING 假的一行"}) == "stop"
    assert title(server) == "第一版"
    assert not any("\n" in record.getMessage() for record in caplog.records if record.name == "whiteboard.webwatch")
    assert say(server, ipad, "192.168.1.9", **BROKEN) == "reload"
    assert title(server) == "白板"


def test_files_lost_on_the_way_are_not_the_interface(start, tmp_path):
    """网一直不好，脚本总有取不到的：重新载入一次，之后接着等。取的是包里没有的脚本，才是界面坏了。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    lost = {"idle": 60, "page": {"lost": True}}
    answers = []
    for _ in range(3):
        page = opened(server, WINDOW)
        age(server)
        answers.append(say(server, page, **lost))
    assert answers == ["reload", "go", "go"] and title(server) == "第一版"
    assert call(server, "GET", "/static/js/nowhere.js")[0] == 404
    assert say(server, page, **lost) == "reload" and title(server) == "白板"


def test_junk_reports_are_refused(start, tmp_path):
    server = start()
    install(server, make(tmp_path / "one", 1))
    for body, status in (
        (b"{", 400),
        (b"[]", 400),
        (b"[" * 100_000, 400),
        (b'{"build": 3, "page": 4, "key": []}', 200),
    ):
        assert call(server, "POST", "/api/web/watch", body)[0] == status


# ---------------------------------------------------------------- 「帮助」菜单


def test_restore_is_gray_until_there_is_something_to_restore(start, tmp_path):
    server = start()
    api = app.NativeApi(server.config, server)
    assert api._can_restore() is False
    api._menu_restore()  # 灰着的点不到；真的调到了也什么都不做
    assert title(server) == "白板"
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    assert api._can_restore() is True
    with api._changing:  # 正在换存储目录：菜单在主线程上问，不能等
        assert api._can_restore() is False
    api._menu_restore()
    assert title(server) == "白板" and api._can_restore() is False


def test_the_window_is_loaded_again_only_when_it_has_to_be(start, tmp_path):
    """装上新的：窗口里的页面自己等停笔再换。退回：窗口直接重新载入。iPad 上打不开、Mac 上好好的：不打断 Mac。"""
    server = start()
    asked = []
    server.on_interface = asked.append
    files = server.app[WEB_KEY]
    for patch in (1, 2, 3):
        install(server, make(tmp_path / str(patch), patch))
    assert asked == [webbundle.LEAVE] * 3
    server.restore_interface()
    assert asked[3:] == [webbundle.RELOAD]
    # 别的设备上打不开：窗口里的页面好好的，不打断它（卡死没有由 webhang 看）
    ipad = opened(server, "?role=ipad")
    age(server)
    assert say(server, ipad, **BROKEN) == "reload"
    assert asked[4:] == [webbundle.IF_STUCK] and title(server) == "白板"
    install(server, make(tmp_path / "4", 4))
    mac = opened(server, WINDOW)
    age(server)
    assert say(server, mac, **BROKEN) == "reload"
    assert asked[5:] == [webbundle.LEAVE, webbundle.RELOAD] and title(server) == "白板"


def test_two_reports_at_once_go_back_only_one_step(start, tmp_path):
    """两台设备同时说打不开：只退一份，不会连上一份也退掉。"""
    server = start()
    for patch in (1, 2):
        install(server, make(tmp_path / str(patch), patch))
    files = server.app[WEB_KEY]

    async def both():
        await asyncio.gather(*(files.give_up(2, "打不开", webbundle.RELOAD) for _ in range(2)))

    server.run_coroutine(both()).result(20)
    assert files.current.patch == 1


def on_disk(tmp_path):
    return json.loads((tmp_path / FOLDER / "state.json").read_text("utf-8"))


def test_opening_the_old_one_while_the_new_one_arrives(start, tmp_path, monkeypatch):
    """新的已经写进盘里、还在等页面取完文件，这时旧的那份报「起来了」：盘上不能被写回旧的。"""
    server = start()
    install(server, make(tmp_path / "1", 1))
    files = server.app[WEB_KEY]
    two = make(tmp_path / "2", 2)

    async def both():
        waiting = asyncio.Event()

        async def quiet():
            waiting.set()
            await asyncio.sleep(0.05)

        monkeypatch.setattr(files, "_quiet", quiet)
        work = asyncio.ensure_future(files.install(two))
        await waiting.wait()
        await asyncio.wait([asyncio.ensure_future(files.opened(1)), work])

    server.run_coroutine(both()).result(30)
    assert files.current.patch == 2 and on_disk(tmp_path)["active"] == [1, 2]


def test_the_switch_waits_until_nobody_is_fetching(start, tmp_path, monkeypatch):
    """页面还在一个个取文件：等它取完再换，取到的才是同一份。"""
    monkeypatch.setattr(webbundle, "QUIET", 1.0)
    monkeypatch.setattr(webbundle, "QUIET_LIMIT", 20.0)
    server = start()
    files, two, times = server.app[WEB_KEY], make(tmp_path / "one", 1), []
    files.on_switch.append(lambda _window: times.append(time.monotonic()))
    work = server.run_coroutine(files.install(two))
    while not (tmp_path / FOLDER / "state.json").exists():  # 写进盘里了，正等着
        get(server, "/static/js/app.js")
    asked = time.monotonic()
    get(server, "/static/js/app.js")
    work.result(30)
    assert times[0] - asked >= webbundle.QUIET


def test_the_files_are_on_disk_before_the_folder_gets_its_name(start, tmp_path, monkeypatch):
    """改名以前，里面每一级目录都落了盘：不然断电以后名字在、里面的文件没了。"""
    server = start()
    synced, sync, replace = [], webbundle._sync_folder, os.replace

    def renamed(source, target):
        if Path(target).name == "1":
            inside = {str(path.relative_to(source)) for path in Path(source).rglob("*") if path.is_dir()}
            assert {"."} | inside <= {os.path.relpath(path, source) for path in synced}
            synced.append("改名")
        replace(source, target)

    monkeypatch.setattr(webbundle, "_sync_folder", lambda path: (synced.append(path), sync(path)))
    monkeypatch.setattr(os, "replace", renamed)
    install(server, make(tmp_path / "one", 1))
    assert "改名" in synced


def test_the_sketch_page_comes_from_the_bundle_too(start, tmp_path):
    server = start()
    sketch = "whiteboard/web/sketch.html"
    install(server, make(tmp_path / "one", 1, {sketch: lambda text: text + "<!-- 第一版 -->"}))
    assert get(server, "/sketch").endswith("<!-- 第一版 -->")


@pytest.mark.parametrize("damage", ["[" * 200_000, "null", '{"format": 1}', "\x00"])
def test_a_previous_one_that_cannot_be_read_is_skipped(start, tmp_path, damage, caplog):
    """上一份的清单坏了，不管怎么坏的：恢复时跳过它，用应用自带的；重新打开应用也一样。"""
    server = start()
    for patch in (1, 2):
        install(server, make(tmp_path / f"b{patch}", patch, titled(f"第{patch}版")))
    (tmp_path / FOLDER / "1" / "manifest.json").write_text(damage, "utf-8")
    assert server.restore_interface() and title(server) == "白板"
    assert any("不能用了" in record.getMessage() for record in caplog.records)
    install(server, make(tmp_path / "b3", 3))
    (tmp_path / FOLDER / "3" / "manifest.json").write_text(damage, "utf-8")
    assert title(start()) == "白板"


def test_signatures_are_checked_on_the_bytes_that_are_used(start, tmp_path):
    """签名在这里验：装的时候、每次启动的时候，给它的就是写进盘里的那份字节；不对就不用。"""
    folder = make(tmp_path / "one", 1)
    (folder / "manifest.sig").write_bytes(b"signature")
    asked = []

    def verify(manifest, signature):
        asked.append((manifest, signature))
        if signature != b"signature":
            raise webbundle.BundleError("签名不对")

    files = webbundle.WebFiles(tmp_path / FOLDER, "x", verify=verify)
    asyncio.run(files.install(folder))
    kept = tmp_path / FOLDER / "1"
    assert asked == [((kept / "manifest.json").read_bytes(), b"signature")]
    assert webbundle.WebFiles(tmp_path / FOLDER, "x", verify=verify).current.patch == 1
    assert len(asked) == 2
    (kept / "manifest.sig").unlink()
    assert webbundle.WebFiles(tmp_path / FOLDER, "x", verify=verify).current is None


def test_any_error_while_checking_only_costs_that_bundle(start, tmp_path, caplog):
    """核对时出了想不到的错（例如验签名的库自己抛的）：只是这一份不能用，接着看上一份。"""
    server = start()
    for patch in (1, 2):
        install(server, make(tmp_path / f"b{patch}", patch))

    def verify(manifest, _signature):
        if json.loads(manifest)["patch"] == 2:
            raise RuntimeError("库里的错")

    assert webbundle.WebFiles(tmp_path / FOLDER, "x", verify=verify).current.patch == 1
    assert any("库里的错" in record.getMessage() for record in caplog.records)


def test_paths_never_leave_the_two_folders():
    for name in ("whiteboard/web/a.js", "packages/inksync/inksync/web/vendor/x-1.2.js", "whiteboard/web/_x.css"):
        assert webbundle._NAME.fullmatch(name)
    for name in ("a/../b.js", "/a/b.js", "a//b.js", "a\\b/c.js", "a/.b.js", "a/b.js\n", "a/字.js", "a/b/", "a"):
        assert not webbundle._NAME.fullmatch(name), name
    assert Path(webbundle.INDEX).name == "index.html"
