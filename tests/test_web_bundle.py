"""界面包装不装得上、换到一半断了怎么样、升级以后还算不算（whiteboard/webbundle.py，docs/backlog/045-web-hotfix.md）。

换上以后页面怎么样，在 tests/e2e/test_web_bundle.py 里用浏览器看。
"""

from __future__ import annotations

import asyncio
import errno
import json
import os
import shutil
import subprocess
import sys
import textwrap
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import web_bundle
from e2e.support import start_server
from web_bundle import APP, INDEX, PAD, install, make, titled, zipped
from whiteboard import __version__, app, webbundle
from whiteboard.server import WATCH_KEY, WEB_KEY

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

    return edit


def listed(name, data=b"x"):
    """文件在，清单里也写着它，SHA-256 都对。"""

    def edit(folder):
        import hashlib

        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
        manifest["files"][name] = hashlib.sha256(data).hexdigest()
        (folder / "manifest.json").write_text(json.dumps(manifest), "utf-8")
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
    "符号链接": (linked, "不是普通文件"),
    "给别的版本的": (edited_manifest(app="1.0.0"), "是给 '1.0.0' 的"),
    "格式不认识": (edited_manifest(format=2), "格式不认识"),
    "补丁号不是数": (edited_manifest(patch="3"), "补丁号不对"),
    "没有清单": (lambda folder: (folder / "manifest.json").unlink(), "没有 manifest.json"),
    "清单坏了": (lambda folder: (folder / "manifest.json").write_text("{"), "不是 JSON"),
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


def test_a_power_cut_at_any_step_leaves_one_whole_interface(start, tmp_path):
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
        from whiteboard import webbundle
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
        files = webbundle.WebFiles(Path(sys.argv[2]), "x")
        assert files.current.patch == 1
        files._unpack(Path(sys.argv[3]))
        print(int(sys.argv[4]) - left)
    """)

    def cut_after(steps):
        shutil.rmtree(tmp_path / FOLDER)
        shutil.copytree(kept, tmp_path / FOLDER)
        command = [sys.executable, "-c", script, str(web_bundle.ROOT), str(tmp_path / FOLDER), str(two), str(steps)]
        return subprocess.run(command, capture_output=True, text=True)

    whole = cut_after(10_000)
    assert whole.returncode == 0, whole.stderr
    steps = int(whole.stdout)
    ends = {}
    # 前面都是一个个文件，断在哪个都一样，挑几个；最后几步是目录、改名、state.json，每一步都试
    for step in [0, 1, 40, *range(steps - 12, steps)]:
        assert cut_after(step).returncode == 9
        files = webbundle.WebFiles(tmp_path / FOLDER, "x")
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
    monkeypatch.setattr(server_module, "WebFiles", lambda root, build: real(root, build, version="9.9.9"))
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


def tell(server, **report):
    return server.run_coroutine(server.app[WATCH_KEY].heard(report)).result(20)


def test_a_page_cannot_say_it_waited_longer_than_it_was_open(start, tmp_path):
    """局域网里随便谁发一条「打不开」：它的页面才打开，不算。"""
    server = start()
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    now = build(server)
    assert tell(server, key="made-up", build=now, kind="mac", idle=9999, stuck=9999, page={}) == "go"
    assert tell(server, key="made-up", build="别的", kind="mac", idle=0, stuck=0, page={}) == "reload"
    assert title(server) == "第一版"


def test_junk_reports_are_refused(start, tmp_path):
    server = start()
    install(server, make(tmp_path / "one", 1))
    for body, status in ((b"{", 400), (b"[]", 400), (b'{"build": 3, "page": 4}', 200)):
        request = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/web/watch", data=body, method="POST")
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as response:
                assert response.status == status
        except urllib.error.HTTPError as exc:
            assert exc.code == status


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
    assert asked == [False] * 3
    server.restore_interface()
    assert asked[3:] == [True]
    server.run_coroutine(files.opened("mac")).result(20)
    watch = server.app[WATCH_KEY]
    watch._opened["old"] = -1e9
    assert tell(server, key="old", build=files.build, kind="ipad", idle=60, stuck=0, page={"error": "x"}) == "reload"
    assert asked[4:] == [False] and files.current is None  # 只留两份，再往前就是出厂的
    install(server, make(tmp_path / "4", 4))
    assert tell(server, key="old", build=files.build, kind="mac", idle=60, stuck=0, page={"error": "x"}) == "reload"
    assert asked[5:] == [False, True] and files.current is None


def test_two_reports_at_once_go_back_only_one_step(start, tmp_path):
    """两台设备同时说打不开：只退一份，不会连上一份也退掉。"""
    server = start()
    for patch in (1, 2):
        install(server, make(tmp_path / str(patch), patch))
    files = server.app[WEB_KEY]

    async def both():
        await asyncio.gather(files.give_up(2, "打不开", False), files.give_up(2, "打不开", False))

    server.run_coroutine(both()).result(20)
    assert files.current.patch == 1


def test_paths_never_leave_the_two_folders():
    for name in ("whiteboard/web/a.js", "packages/inksync/inksync/web/vendor/x-1.2.js", "whiteboard/web/_x.css"):
        assert webbundle._NAME.fullmatch(name)
    for name in ("a/../b.js", "/a/b.js", "a//b.js", "a\\b/c.js", "a/.b.js", "a/b.js\n", "a/字.js", "a/b/", "a"):
        assert not webbundle._NAME.fullmatch(name), name
    assert Path(webbundle.INDEX).name == "index.html"
