"""iPad 外壳的分发与发现：安装页、版本接口、IPA 下载、Bonjour 注册。"""

import asyncio
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from tests.test_server import make_client, run
from whiteboard import __version__, ipadshell, netinfo
from whiteboard.config import Config
from whiteboard.runner import ServerThread
from whiteboard.server import CONFIG_KEY

ROOT = Path(__file__).resolve().parents[1]


def test_bridge_range_matches_the_web_page():
    """Mac 端报给外壳的接口版本范围，必须和网页自己声明的一致。"""
    source = (ROOT / "packages/inksync/inksync/web/input.js").read_text("utf-8")
    match = re.search(r"export const SHELL_BRIDGE = \[(\d+), (\d+)\];", source)
    assert match, "input.js 里找不到 SHELL_BRIDGE"
    assert tuple(int(v) for v in match.groups()) == ipadshell.BRIDGE


def test_exporting_is_a_download_not_a_navigation():
    """导出不能给 location.href 赋值。

    外壳是一个 WKWebView，赋值 location.href 是一次导航：白板页面被换走，
    WebSocket 跟着断，界面上看到的就是一句连接断开，文件也没存下来。带 download
    的链接外壳会当成下载接住（见 ShellViewController 的 WKDownloadDelegate）。
    """
    dialog_js = (ROOT / "whiteboard/web/static/js/ui-export.js").read_text("utf-8")
    exporter_js = (ROOT / "packages/inksync/inksync/web/exporter.js").read_text("utf-8")
    # 导出对话框 POST 拿到文件，转成 blob: 链接，再走带 download 的链接
    assert "URL.createObjectURL(await response.blob())" in dialog_js
    assert "downloadURL(url, name)" in dialog_js
    assert "location.href" not in dialog_js
    assert "link.download" in exporter_js
    # PNG 也不能直接下 data: 链接，WKWebView 下不了，要先转成 blob:
    assert "URL.createObjectURL" in exporter_js

    swift = (ROOT / "ipad/Whiteboard/ShellViewController.swift").read_text("utf-8")
    assert "WKDownloadDelegate" in swift
    assert "navigationAction.shouldPerformDownload" in swift
    assert "UIActivityViewController" in swift  # 下完了交给系统的分享面板


def test_the_page_can_ask_the_shell_to_switch_macs():
    """局域网里有好几台 Mac 时，从页面的设置里换一台；两边的命令名要对得上。"""
    shell_js = (ROOT / "packages/inksync/inksync/web/shell.js").read_text("utf-8")
    # 界面拆成了 ui.js 和几个 ui-*.js，调用在哪一个里都算
    ui_js = "".join(path.read_text("utf-8") for path in sorted((ROOT / "whiteboard/web/static/js").glob("ui*.js")))
    swift = (ROOT / "ipad/Whiteboard/ShellViewController.swift").read_text("utf-8")
    assert "export function shellCommand(" in shell_js
    assert 'shellCommand("rediscover")' in ui_js
    assert 'body["type"] as? String == "rediscover"' in swift
    # 只找到一台也要列出来，否则「换一台」会直接又连回原来那台
    assert "plan.search(switching: true)" in swift


def test_the_shell_connection_steps_are_tested_when_the_shell_is_built():
    """Mac 没开时外壳每一步怎么走，用例用 Swift 写（ipad/Tests），CI 编译外壳时先跑。这里保证它没被漏掉。"""
    project = (ROOT / "ipad/project.yml").read_text("utf-8")
    assert "preBuildScripts" in project and "Tests/run.sh" in project
    assert "ConnectionPlan.swift" in (ROOT / "ipad/Tests/run.sh").read_text("utf-8")


@pytest.mark.skipif(sys.platform != "darwin", reason="要 Mac 上的 swiftc")
def test_shell_connection_steps():
    result = subprocess.run(["sh", str(ROOT / "ipad/Tests/run.sh")], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr


def test_version_needs_no_permission_and_reports_no_ipa_from_source(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, _app):
            response = await client.get("/ipad/version")
            assert response.status == 200
            assert await response.json() == {"version": __version__, "ipa": False, "bridge": [1, 1]}
            missing = await client.get(f"/ipad/{ipadshell.IPA_NAME}")
            assert missing.status == 404

    run(main())


def test_install_page_without_ipa_points_to_the_release(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, app):
            port = app[CONFIG_KEY].port
            response = await client.get("/ipad", params={"host": "studio.local"})
            body = await response.text()
            assert response.status == 200
            assert "这个版本没有附带外壳" in body
            assert "https://github.com/Maimai-l/white-board/releases" in body
            assert "apple-magnifier://" not in body
            # 「打开外壳」把这台 Mac 的地址交给外壳，全程不用输入文字
            assert f'href="whiteboard-shell://connect?host=studio.local&amp;port={port}"' in body

    run(main())


def test_install_page_and_download_with_a_bundled_ipa(tmp_path, monkeypatch):
    ipa = tmp_path / "Whiteboard.ipa"
    ipa.write_bytes(b"PK\x03\x04 fake ipa")
    monkeypatch.setattr(ipadshell, "ipa_path", lambda: ipa)

    async def main():
        async with make_client(tmp_path) as (client, app):
            port = app[CONFIG_KEY].port
            body = await (await client.get("/ipad", params={"host": "studio.local"})).text()
            assert "安装白板外壳" in body
            assert f'href="apple-magnifier://install?url=http://studio.local:{port}/ipad/Whiteboard.ipa"' in body
            info = await (await client.get("/ipad/version")).json()
            assert info["ipa"] is True
            response = await client.get("/ipad/Whiteboard.ipa")
            assert response.status == 200
            assert await response.read() == ipa.read_bytes()

    run(main())


def fake_ipa(path, build, rev, binary=True):
    """一个最小的 IPA：zip 里 Payload/Whiteboard.app/Info.plist（xcodebuild 写的是二进制 plist）。"""
    import plistlib
    import zipfile

    info = {"CFBundleShortVersionString": "1.3.0", "CFBundleVersion": build, "WBShellRevision": rev}
    fmt = plistlib.FMT_BINARY if binary else plistlib.FMT_XML
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Payload/Whiteboard.app/Info.plist", plistlib.dumps(info, fmt=fmt))
        archive.writestr("Payload/Whiteboard.app/Whiteboard", b"binary")
    return path


def test_version_reports_the_bundled_shell_build_and_revision(tmp_path, monkeypatch):
    """用户反馈：alpha 之间 iPad 外壳从不提示更新。版本号都是 1.3.0，外壳去掉 -alpha 后缀再比，
    永远一样。现在回复里带上 Mac 附带的外壳自己的构建号和指纹（外壳和它带着的网页），
    外壳的源码变了才提示。"""
    ipa = fake_ipa(tmp_path / "Whiteboard.ipa", "20261122.071630", "3f9c2a1b7d4e")
    monkeypatch.setattr(ipadshell, "ipa_path", lambda: ipa)

    async def main():
        async with make_client(tmp_path) as (client, _app):
            info = await (await client.get("/ipad/version")).json()
            assert info["build"] == "20261122.071630"
            assert info["rev"] == "3f9c2a1b7d4e"

    run(main())


def test_an_unreadable_ipa_still_reports_a_version(tmp_path, monkeypatch, caplog):
    ipa = tmp_path / "Whiteboard.ipa"
    ipa.write_bytes(b"PK\x03\x04 fake ipa")
    monkeypatch.setattr(ipadshell, "ipa_path", lambda: ipa)
    info = ipadshell.version_info()
    assert info["ipa"] is True and info["version"] == __version__
    assert "build" not in info and "rev" not in info
    assert "读不了外壳" in caplog.text


def test_install_page_uses_the_local_hostname_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(netinfo, "local_hostname", lambda: "mac-mini.local")

    async def main():
        async with make_client(tmp_path) as (client, _app):
            body = await (await client.get("/ipad")).text()
            assert "whiteboard-shell://connect?host=mac-mini.local&amp;port=" in body

    run(main())


def test_ipa_is_looked_up_in_the_resource_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(ipadshell.resources, "resource_root", lambda: tmp_path)
    assert ipadshell.ipa_path() is None
    (tmp_path / "ipad").mkdir()
    (tmp_path / "ipad" / "Whiteboard.ipa").write_bytes(b"x")
    assert ipadshell.ipa_path() == tmp_path / "ipad" / "Whiteboard.ipa"


# ------------------------------------------------------------------ Bonjour


def test_txt_record_is_length_prefixed():
    assert netinfo.txt_record({"host": "a.local", "port": "8848"}) == b"\x0chost=a.local\x09port=8848"
    long = netinfo.txt_record({"name": "x" * 400})
    assert long[0] == 255 and len(long) == 256


def test_bonjour_fields_carry_host_port_version_and_name(monkeypatch):
    monkeypatch.setattr(netinfo, "local_hostname", lambda: "studio.local")
    monkeypatch.setattr(netinfo, "computer_name", lambda: "工作室的 Mac")
    assert netinfo.bonjour_fields(8849, "1.3.0") == {
        "host": "studio.local",
        "port": "8849",
        "version": "1.3.0",
        "name": "工作室的 Mac",
        # 外壳按 source 选服务；白板自己的入口是 iPad 界面
        "source": "whiteboard",
        "path": "/?role=ipad",
    }
    other = netinfo.bonjour_fields(8900, "", source="qb", path="/", name="刷题")
    assert (other["source"], other["path"], other["name"]) == ("qb", "/", "刷题")


def test_other_services_can_advertise_themselves(monkeypatch):
    """其他项目（例如刷题）用 advertise 注册同一种服务，外壳用 @qb 找到它。"""
    from aiohttp import web

    registered = []

    class FakeDNSSD:
        def register(self, name, regtype, port, txt):
            registered.append((name, regtype, port, txt))
            return "ref"

        def deallocate(self, ref):
            registered.append("gone")

    monkeypatch.setattr(netinfo.sys, "platform", "darwin")
    monkeypatch.setattr(netinfo, "_DNSSD", FakeDNSSD)
    monkeypatch.setattr(netinfo, "local_hostname", lambda: "studio.local")
    monkeypatch.setattr(netinfo, "computer_name", lambda: "Studio")

    app = web.Application()
    netinfo.advertise(app, 8900, "qb", path="/apps/qb/", name="刷题")

    async def main():
        for hook in app.on_startup:
            await hook(app)
        for hook in app.on_cleanup:
            await hook(app)

    asyncio.run(main())
    fields = {
        "host": "studio.local",
        "port": "8900",
        "version": "",
        "name": "刷题",
        "source": "qb",
        "path": "/apps/qb/",
    }
    assert registered == [("刷题", "_whiteboard._tcp", 8900, netinfo.txt_record(fields)), "gone"]

    import pytest

    with pytest.raises(ValueError):
        netinfo.advertise(web.Application(), 8900, "@QB")
    with pytest.raises(ValueError):
        netinfo.advertise(web.Application(), 8900, "qb", path="apps/qb")


def test_bonjour_uses_the_system_responder_on_macos(monkeypatch):
    """macOS 上走 DNSServiceRegister，不再起第二个 mDNS 响应程序。"""
    calls = []

    class FakeDNSSD:
        def register(self, name, regtype, port, txt):
            calls.append(("register", name, regtype, port, txt))
            return "ref"

        def deallocate(self, ref):
            calls.append(("deallocate", ref))

    def no_zeroconf(*args, **kwargs):
        raise AssertionError("macOS 上不能用 zeroconf")

    monkeypatch.setattr(netinfo.sys, "platform", "darwin")
    monkeypatch.setattr(netinfo, "_DNSSD", FakeDNSSD)
    monkeypatch.setattr(netinfo, "MDNSAdvertiser", no_zeroconf)
    monkeypatch.setattr(netinfo, "local_hostname", lambda: "studio.local")
    monkeypatch.setattr(netinfo, "computer_name", lambda: "Studio")

    async def main():
        service = netinfo.BonjourService(8849, "1.3.0", more={"library": "a1b2"})
        assert await service.start() is True
        await service.stop()

    asyncio.run(main())
    fields = {
        "host": "studio.local",
        "port": "8849",
        "version": "1.3.0",
        "name": "Studio",
        "source": "whiteboard",
        "path": "/?role=ipad",
        "library": "a1b2",
    }
    assert calls == [
        ("register", "Studio", "_whiteboard._tcp", 8849, netinfo.txt_record(fields)),
        ("deallocate", "ref"),
    ]


def test_bonjour_failure_is_only_logged(monkeypatch):
    class Broken:
        def register(self, *args):
            raise OSError("DNSServiceRegister 返回 -65537")

        def deallocate(self, ref):
            raise AssertionError("没注册成功就不该注销")

    monkeypatch.setattr(netinfo.sys, "platform", "darwin")
    monkeypatch.setattr(netinfo, "_DNSSD", Broken)
    monkeypatch.setattr(netinfo, "computer_name", lambda: "Studio")

    async def main():
        service = netinfo.BonjourService(8848, "1.3.0")
        assert await service.start() is False
        await service.stop()

    asyncio.run(main())


def test_bonjour_uses_zeroconf_elsewhere(monkeypatch):
    seen = {}

    class FakeAdvertiser:
        def __init__(self, port, name, service_type, properties):
            seen.update(port=port, name=name, type=service_type, props=properties)

        async def start(self):
            return True

        async def stop(self):
            seen["stopped"] = True

    monkeypatch.setattr(netinfo.sys, "platform", "linux")
    monkeypatch.setattr(netinfo, "MDNSAdvertiser", FakeAdvertiser)
    monkeypatch.setattr(netinfo, "computer_name", lambda: "box")

    async def main():
        service = netinfo.BonjourService(8850, "1.3.0")
        assert await service.start() is True
        await service.stop()

    asyncio.run(main())
    assert seen["type"] == "_whiteboard._tcp"
    assert seen["props"]["port"] == "8850"
    assert seen["stopped"] is True


def make_config(tmp_path, port):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    config.port = port
    return config


def test_bonjour_registers_the_port_actually_in_use(tmp_path, monkeypatch):
    """端口被占用顺延之后，TXT 里写的是顺延后的端口：外壳下次启动就能连到新端口。"""
    ports, libraries = [], []
    registered = threading.Event()

    class Recording:
        def __init__(self, port, version, more):
            ports.append(port)
            libraries.append(more["library"])
            registered.set()

        async def start(self):
            return True

        async def stop(self):
            pass

    import whiteboard.runner as runner

    monkeypatch.setattr(runner, "BonjourService", Recording)
    first = ServerThread(make_config(tmp_path, 8481), advertise=False, bonjour=False)
    first.start()
    second = ServerThread(make_config(tmp_path / "other", 8481), advertise=False, bonjour=True)
    try:
        port = second.start()
        assert port == first.port + 1
        assert registered.wait(timeout=5), "Bonjour 一直没有注册"
        assert ports == [port]
        assert libraries == [second.hub.shared.id()]
    finally:
        second.stop()
        first.stop()


def test_bonjour_failure_does_not_break_startup(tmp_path, monkeypatch):
    async def boom(self):
        raise RuntimeError("mDNSResponder 不在")

    monkeypatch.setattr(netinfo.BonjourService, "start", boom)
    server = ServerThread(make_config(tmp_path, 8485), advertise=False, bonjour=True)
    port = server.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ipad/version", timeout=5) as response:
            assert response.status == 200
    finally:
        server.stop()


def test_bonjour_is_on_by_default_only_on_macos(monkeypatch):
    monkeypatch.setattr(netinfo.sys, "platform", "darwin")
    assert netinfo.bonjour_default() is True
    monkeypatch.setattr(netinfo.sys, "platform", "linux")
    assert netinfo.bonjour_default() is False


@pytest.mark.skipif(sys.platform != "darwin", reason="DNSServiceRegister 只在 macOS 上有")
def test_dnssd_binding_registers_on_macos():  # pragma: no cover - 只在 Mac 上跑
    dnssd = netinfo._DNSSD()
    ref = dnssd.register("白板测试", "_whiteboard._tcp", 65000, netinfo.txt_record({"port": "65000"}))
    dnssd.deallocate(ref)


def test_the_shell_reads_the_source_setting_and_txt_fields():
    """外壳「设置」里的「来源」和 Swift 里读的是同一个 key；发现时读 TXT 的 source 和 path。"""
    import plistlib

    ipad = Path(__file__).resolve().parents[1] / "ipad" / "Whiteboard"
    with open(ipad / "Settings.bundle" / "Root.plist", "rb") as handle:
        keys = {item.get("Key") for item in plistlib.load(handle)["PreferenceSpecifiers"]}
    swift = (ipad / "MacAddress.swift").read_text("utf-8")
    assert "shell_source" in keys and '"shell_source"' in swift
    discovery = (ipad / "MacDiscovery.swift").read_text("utf-8")
    assert 'txt["source"]' in discovery and 'txt["path"]' in discovery and 'txt["library"]' in discovery
    delegate = (ipad / "AppDelegate.swift").read_text("utf-8")
    assert 'url.host == "open"' in delegate


# 用户 iPad 上那个外壳发来的请求头，原样取自用户 2026-12-13 发回的日志
LEGACY_UA = "Whiteboard/20261122.093530 CFNetwork/1335.0.3 Darwin/21.6.0"


def legacy_shell_offers(info, own_version="1.3.0"):
    """2026-11-22 之前的外壳怎么判断（8bb640b 的 MacAddress.swift ShellVersion.isNewer，逐行照搬）。"""

    def parts(text):
        text = text[1:] if text[:1] in "vV" else text
        trimmed = text.split("-", 1)[0]
        out = []
        for part in trimmed.split("."):
            digits = ""
            for ch in part:
                if not ch.isdigit():
                    break
                digits += ch
            out.append(int(digits) if digits else 0)
        return out

    a, b = parts(info["version"]), parts(own_version)
    for i in range(max(len(a), len(b))):
        x, y = (a[i] if i < len(a) else 0), (b[i] if i < len(b) else 0)
        if x != y:
            return info["ipa"] is True and x > y
    return False


def bundled(tmp_path, monkeypatch, build="20261213.143131", rev="06b9507cdc03"):
    ipa = fake_ipa(tmp_path / "Whiteboard.ipa", build, rev)
    monkeypatch.setattr(ipadshell, "ipa_path", lambda: ipa)
    monkeypatch.setattr(ipadshell, "__version__", "1.3.0")  # 用户当时的版本；升版本号不影响这些测试


def ask(tmp_path, headers=None, params=None):
    async def main():
        async with make_client(tmp_path) as (client, _app):
            return await (await client.get("/ipad/version", headers=headers or {}, params=params or {})).json()

    return run(main())


def test_the_shell_on_the_users_ipad_is_offered_the_update(tmp_path, monkeypatch, caplog):
    """用户 2026-12-13：外壳为什么没有自动提示更新。用户的外壳是 2026-11-22 的旧构建，只会比版本号，
    alpha 之间版本号都是 1.3.0，所以永远不提示。Mac 要用它听得懂的方式回答。"""
    bundled(tmp_path, monkeypatch)
    with caplog.at_level("INFO", logger="whiteboard.ipadshell"):
        info = ask(tmp_path, headers={"User-Agent": LEGACY_UA})
    assert legacy_shell_offers(info), info
    assert info["version"] == "1.3.0.20261213.143131"
    assert "只比版本号的旧外壳 20261122.093530" in caplog.text and "提示更新" in caplog.text


def test_the_old_shell_is_not_offered_its_own_build(tmp_path, monkeypatch):
    bundled(tmp_path, monkeypatch, build="20261122.093530")
    assert not legacy_shell_offers(ask(tmp_path, headers={"User-Agent": LEGACY_UA}))


def test_a_new_shell_is_told_whether_to_update(tmp_path, monkeypatch):
    bundled(tmp_path, monkeypatch)
    ua = {"User-Agent": "Whiteboard/20261214.090000 CFNetwork/1335.0.3 Darwin/21.6.0"}
    # 外壳源码没变（只改了网页的 alpha）：不提示
    same = ask(tmp_path, headers=ua, params={"build": "20261201.080000", "rev": "06b9507cdc03"})
    assert same["update"] is False and same["version"] == "1.3.0"
    # 外壳源码变了、Mac 带的更新：提示
    changed = ask(tmp_path, params={"build": "20261201.080000", "rev": "aaaaaaaaaaaa"})
    assert changed["update"] is True
    # 自己比 Mac 带的还新（Mac 没更新）：不提示
    newer = ask(tmp_path, params={"build": "20261215.080000", "rev": "aaaaaaaaaaaa"})
    assert newer["update"] is False


def test_a_shell_that_compares_revisions_itself_gets_the_plain_answer(tmp_path, monkeypatch):
    bundled(tmp_path, monkeypatch)
    info = ask(tmp_path, headers={"User-Agent": "Whiteboard/20261122.094219 CFNetwork/1335.0.3 Darwin/21.6.0"})
    assert info["version"] == "1.3.0" and "update" not in info and info["rev"] == "06b9507cdc03"
