"""提交反馈和拷贝日志（docs/backlog/030-feedback-and-logs.md）：像页面一样发请求，看假的 GitHub 收到了什么。

``Mac`` 是运行一次的应用，``Mac.page()`` 是一个打开着白板的页面；关掉再用同一个目录开一次就是重启。钟是自己拨的。
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import logging.handlers
import os
import shutil
import sys
import threading
import time
from contextlib import asynccontextmanager

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from fake_github import CODE, TOKEN, FakeGitHub
from whiteboard import feedback, ghsend, resources
from whiteboard.config import Config
from whiteboard.feedback import Clock
from whiteboard.routes.feedback import CAPTURE_KEY, FEEDBACK_KEY
from whiteboard.runner import ServerThread
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" * 200_000  # 比平常接口的上限大
FAR = {"X-Forwarded-For": "192.0.2.7"}  # 带着它的请求不算这台 Mac 自己的


class FakeClock(Clock):
    def __init__(self):
        self.now = float(int(time.time()))

    def time(self):
        return self.now

    async def wait(self, event, seconds):
        until = self.now + seconds
        while self.now < until and not event.is_set():
            await asyncio.sleep(0.002)


async def until(condition, what="", timeout=15):
    """等一个条件成立；``condition`` 可以是协程函数。"""
    end = time.monotonic() + timeout
    while True:
        value = condition()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        assert time.monotonic() < end, f"等不到：{what or condition}"
        await asyncio.sleep(0.005)


class Page:
    """一个打开着白板的页面。"""

    def __init__(self, mac, ws, name, far):
        self.mac, self.ws, self.name = mac, ws, name
        self.headers = FAR if far else {}
        self.heard = []  # 收到的 feedback、feedback-login 消息
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        async for msg in self.ws:
            content = json.loads(msg.data)
            if content["t"].startswith("feedback"):
                self.heard.append(content)

    async def close(self):
        await self.ws.close()
        await self._reader

    async def ask(self, method, path, **kwargs):
        params = {"client": self.name, **kwargs.pop("params", {})}
        response = await self.mac.http.request(method, path, params=params, headers=self.headers, **kwargs)
        body = await response.read()
        return response.status, json.loads(body) if response.content_type == "application/json" else body

    async def submit(self, text="写字时卡住了", id="report-0001", screen=PNG, **meta):
        form = aiohttp.FormData()
        form.add_field("meta", json.dumps({"id": id, "text": text, **meta}), content_type="application/json")
        if screen is not None:
            form.add_field("screen", screen, filename="screen.png", content_type="image/png")
        return await self.ask("POST", "/api/feedback", data=form)

    async def copy_log(self, **params):
        status, text = await self.ask("GET", "/api/feedback/log", params=params)
        return status, text.decode("utf-8")

    async def waiting(self):
        status, body = await self.ask("GET", "/api/feedback")
        assert status == 200
        return [(item["title"], item["state"]) for item in body["items"]]


class Mac:
    def __init__(self, tmp_path):
        self.root = tmp_path / "home"
        self.clock = FakeClock()
        self.address = "192.0.2.1"
        self.picture = PNG
        self.pages = []

    @property
    def outbox(self):
        return self.root / "feedback"

    @asynccontextmanager
    async def running(self):
        config = Config(path=self.root / "config.json")
        config.data_dir = self.root / "data"
        self.app = create_app(config, BoardStore(config.data_dir))
        self.box = self.app[FEEDBACK_KEY]
        self.box.clock = self.clock
        self.box.address = lambda: self.address
        self.app[CAPTURE_KEY] = lambda: self.picture
        async with TestClient(TestServer(self.app)) as self.http:
            self.pages = []
            try:
                yield self
            finally:
                for page in self.pages:
                    await page.close()

    async def page(self, device="mac", name=None, far=False):
        ws = await self.http.ws_connect("/ws", headers=FAR if far else {})
        name = name or f"{device}-page"
        await ws.send_json({"t": "hello", "v": 2, "client": name, "device": device, "follow": True})
        assert (await ws.receive_json())["t"] == "init"
        page = Page(self, ws, name, far)
        self.pages.append(page)
        return page

    def ipad(self, name="ipad-page"):
        return self.page("ipad", name, far=True)


@pytest.fixture
def mac(tmp_path):
    return Mac(tmp_path)


@pytest.fixture
def github(tmp_path, monkeypatch):
    with FakeGitHub(tmp_path / "github") as github:
        monkeypatch.setenv(ghsend.GH_ENV, github.gh)
        yield github


@pytest.fixture(autouse=True)
def logfile(tmp_path):
    """应用自己写的日志文件，和打包运行时一样。返回 ``write(几秒之前, 文字)``。"""
    root = logging.getLogger()
    path = tmp_path / "Whiteboard.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1 << 20, backupCount=2, encoding="utf-8")
    handler.setFormatter(resources.log_formatter())
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield path
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
        handler.close()


def line(at, text):
    return f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(at))} INFO    whiteboard: {text}\n"


def only(github):
    """分支上只有一份反馈：返回 (文件夹, 它的文件)。"""
    ((folder, files),) = github.folders().items()
    return folder, files


# -------------------------------------------------------------------- 正常送到


def test_a_report_from_the_mac(mac, github):
    async def main():
        async with mac.running():
            page = await mac.page()
            github.held["look"] = threading.Event()
            status, answer = await page.submit("写字时卡住了\n第二行")
            assert (status, answer) == (200, {"id": "report-0001", "state": "sending"}), "不等送到就返回"
            assert await page.waiting() == [("写字时卡住了", "sending")]
            github.held.pop("look").set()
            heard = await until(lambda: page.heard, "送到的通知")
            assert heard[0]["t"] == "feedback" and heard[0]["id"] == "report-0001" and heard[0]["state"] == "sent"
            assert await page.waiting() == [], "送到了就从列表里消失"
            assert await page.ask("GET", "/api/feedback/report-0001") == (200, {"id": "report-0001", "state": "sent"})

    asyncio.run(main())
    folder, files = only(github)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(mac.clock.now))
    assert folder == f"whiteboard-feedback/{stamp}-mac-report00"
    assert set(files) == {"report.md", "log.txt", "screen.png"}
    assert files["screen.png"] == PNG
    report = files["report.md"].decode()
    assert report.startswith("写字时卡住了\n第二行\n")
    for name in ("版本：", "外壳构建号：", "设备：Mac", "Mac：", "白板：白板，0 笔，0 个文字框", "时间："):
        assert f"- {name}" in report
    (comment,) = github.comments
    assert comment.splitlines() == [f"`{folder}/`", "", "> 写字时卡住了", "> 第二行"]
    assert not (mac.outbox / "report-0001").exists()


def test_a_report_from_the_ipad(mac, github):
    device = {"model": "iPad8,9", "os": "iPadOS 15.6", "shell": "20261222.101500"}

    async def main():
        async with mac.running():
            desk, pad, other = await mac.page(), await mac.ipad(), await mac.ipad("ipad-two")
            status, answer = await pad.submit("笔迹断了", device=device)
            assert (status, answer["state"]) == (200, "sending")
            await until(lambda: pad.heard and desk.heard and other.heard, "三个页面都收到通知")
            assert pad.heard == [{"t": "feedback", "id": "report-0001", "state": "sent"}]
            assert other.heard == pad.heard, "写了什么不给别的设备"
            assert (desk.heard[0]["title"], desk.heard[0]["source"]) == ("笔迹断了", "ipad")

    asyncio.run(main())
    folder, files = only(github)
    assert "-ipad-" in folder
    report = files["report.md"].decode()
    assert "- 外壳构建号：20261222.101500\n- 设备：iPad，iPad8,9，iPadOS 15.6\n" in report


@pytest.mark.parametrize("left_out", ["screen.png", "log.txt"])
def test_what_is_unticked_is_not_sent(mac, github, left_out):
    async def main():
        async with mac.running():
            page = await mac.page()
            if left_out == "screen.png":
                await page.submit(screen=None)
            else:
                await page.submit(log=False)
            await until(lambda: page.heard)

    asyncio.run(main())
    assert set(only(github)[1]) == {"report.md", "log.txt", "screen.png"} - {left_out}


def test_the_board_summary_counts_without_naming(mac, github):
    async def main():
        async with mac.running():
            page = await mac.page()
            hub = mac.app[HUB_KEY]
            await hub.rename_board(hub.current_id, "私人名字")
            pen = {"tool": "pen", "color": "#000000", "w": 3, "p": [0, 0, 0.5, 9, 9, 0.5]}
            words = {"id": "t1", "tool": "text", "color": "#000000", "p": [0, 0, 0, 90, 30, 0], "x": "秘密", "fs": 20}
            strokes = [{**pen, "id": "s1"}, {**pen, "id": "s2"}, words]
            await page.ws.send_json({"t": "op", "cid": "c1", "op": {"op": "add", "strokes": strokes}})
            await until(lambda: len(hub.board().strokes) == 3, "画上去了")
            await page.submit(log=False)
            await until(lambda: page.heard)

    asyncio.run(main())
    report = only(github)[1]["report.md"].decode()
    assert "- 白板：白板，2 笔，1 个文字框\n" in report
    assert "私人名字" not in report and "秘密" not in report


def test_it_works_in_the_app_s_server_thread(tmp_path, github):
    """应用里服务端跑在后台线程：那里也要能运行 gh。"""
    config = Config(path=tmp_path / "home" / "config.json")
    config.data_dir = tmp_path / "home" / "data"
    config.port = 8541
    server = ServerThread(config, advertise=False, bonjour=False)
    server.start()
    try:
        box = server.app[FEEDBACK_KEY]
        item = feedback.new_item("report-0001", "写字时卡住了", "mac", time.time(), time.time(), ["report.md"])
        server.run_coroutine(box.submit(item, {"report.md": b"x"})).result(10)
        asyncio.run(until(lambda: github.comments))
    finally:
        server.stop()
    assert only(github) == (item.folder, {"report.md": b"x"})


# -------------------------------------------------------------------- 送不出去


def test_offline_then_restart_then_online_sends_it_once(mac, github):
    github.online = False

    async def first_run():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
            assert [item["state"] for item in page.heard] == ["network"]
            assert await page.waiting() == [("写字时卡住了", "network")]

    async def second_run():
        async with mac.running():
            page = await mac.page()
            assert [title for title, _ in await page.waiting()] == ["写字时卡住了"], "重启后还在"
            await until(lambda: page.heard)
            github.online = True
            mac.clock.now += 3600
            await until(lambda: page.heard[-1]["state"] == "sent")
            assert await page.waiting() == []

    asyncio.run(first_run())
    asyncio.run(second_run())
    asyncio.run(second_run_is_quiet(mac, github))
    assert len(github.folders()) == len(github.comments) == 1


async def second_run_is_quiet(mac, github):
    """送到之后再重启：什么也不送，编号还认得。"""
    before = len(github.requests)
    async with mac.running():
        page = await mac.page()
        assert await page.waiting() == []
        assert (await page.submit())[1]["state"] == "sent"
        assert await page.waiting() == []
    assert len(github.requests) == before


def test_it_waits_longer_each_time(mac, github, monkeypatch):
    waits = []
    pause = feedback.Feedback._pause

    async def noted(self, entry, seconds):
        waits.append(seconds)
        await pause(self, entry, seconds)

    monkeypatch.setattr(feedback.Feedback, "_pause", noted)
    github.failing["look"] = 503

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            for tried in range(1, 10):
                await until(lambda n=tried: len(waits) == n, "又等上了")
                asked = len(github.requests)
                mac.clock.now += waits[-1] - 1
                await asyncio.sleep(0.05)  # 证明「没有发生」：还差一秒时不能再试
                assert len(github.requests) == asked
                mac.clock.now += 1
            assert [item["state"] for item in page.heard] == ["network"], "状态没变就不再通知"

    asyncio.run(main())
    assert waits == sorted(waits) and waits[0] <= 30 and waits[-1] > waits[0] * 10
    assert waits[-1] == waits[-2] <= 3600, "到顶了就不再变长"


def test_a_new_network_is_tried_at_once(mac, github):
    """没有网络时地址是空的；接上了不用等到下一次。"""
    github.online, mac.address = False, None

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
            github.online, mac.address = True, "192.0.2.9"
            mac.clock.now += feedback.GLANCE
            await until(lambda: page.heard[-1]["state"] == "sent")

    asyncio.run(main())


def test_only_the_comment_is_made_up(mac, github):
    github.failing["comment"] = 502

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
            assert len(github.folders()) == 1 and github.comments == []
        async with mac.running():  # 重启也一样
            page = await mac.page()
            await until(lambda: page.heard)
            del github.failing["comment"]
            mac.clock.now += 60
            await until(lambda: page.heard[-1]["state"] == "sent")

    asyncio.run(main())
    assert len(github.folders()) == len(github.comments) == 1
    assert github.requests.count("move") == 1


def test_one_stuck_report_does_not_hold_back_the_others(mac, github):
    async def main():
        async with mac.running():
            page = await mac.page()
            github.held["blob"] = threading.Event()
            await page.submit("慢的一份", id="report-slow")
            await until(lambda: "blob" in github.requests, "慢的那份在上传")
            stuck = github.held.pop("blob")
            for n in range(3):
                assert (await page.submit(f"第 {n} 份", id=f"report-{n}000"))[0] == 200
            await until(lambda: len(github.comments) == 3, "其他的照送")
            await until(lambda: len(page.heard) == 3)
            assert await page.waiting() == [("慢的一份", "sending")]
            stuck.set()
            await until(lambda: len(github.comments) == 4)
        assert len(github.folders()) == 4

    asyncio.run(main())


def test_a_report_that_gets_through_wakes_the_waiting_ones(mac, github):
    github.online = False

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit("先交的", id="report-one1")
            await until(lambda: page.heard)
            github.online = True
            await page.submit("后交的", id="report-two2")
            await until(lambda: len(github.comments) == 2, "钟没有走，两份都送到了")

    asyncio.run(main())


# -------------------------------------------------------------------- 登录


def test_login_expired_then_logged_in(mac, github):
    github.logged_in = False

    async def main():
        async with mac.running():
            desk, pad = await mac.page(), await mac.ipad()
            await pad.submit()
            await until(lambda: pad.heard and desk.heard)
            assert pad.heard[0]["state"] == desk.heard[0]["state"] == "login"
            assert await desk.waiting() == [("写字时卡住了", "login")]

            status, prompt = await desk.ask("POST", "/api/feedback/login")
            assert status == 200 and prompt["code"] == CODE and prompt["url"].startswith("https://github.com/")
            assert (await desk.ask("POST", "/api/feedback/login"))[1] == prompt, "再点一次还是同一个验证码"
            github.approve_login()
            await until(lambda: pad.heard[-1]["state"] == "sent", "登录好了自动发出，钟没有走")
            assert {"t": "feedback-login", "ok": True} in desk.heard
            assert all(item["t"] == "feedback" for item in pad.heard), "登录的事不告诉别的设备"

    asyncio.run(main())
    assert len(github.comments) == 1


def test_logged_in_from_somewhere_else(mac, github):
    """用户自己在终端里登录：隔一阵再试时就发出去了。"""
    github.logged_in = False

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
            github.logged_in = True
            mac.clock.now += 3600
            await until(lambda: page.heard[-1]["state"] == "sent")

    asyncio.run(main())


def test_login_that_cannot_start(mac, github, monkeypatch):
    async def main():
        async with mac.running():
            page = await mac.page()
            github.online = False
            assert await page.ask("POST", "/api/feedback/login") == (503, {"error": "network"})
            monkeypatch.setenv(ghsend.GH_ENV, "")
            assert await page.ask("POST", "/api/feedback/login") == (503, {"error": "no-gh"})

    asyncio.run(main())


def test_a_declined_login_is_told(mac, github):
    async def main():
        async with mac.running():
            page = await mac.page()
            await page.ask("POST", "/api/feedback/login")
            github.approve_login(False)
            await until(lambda: page.heard)
            assert page.heard == [{"t": "feedback-login", "ok": False}]
            assert (await page.ask("POST", "/api/feedback/login"))[0] == 200, "还能再来一次"

    asyncio.run(main())


# -------------------------------------------------------------------- 日志


def test_only_the_last_thirty_minutes(mac, github, logfile):
    now = mac.clock.now
    logfile.with_name("Whiteboard.log.1").write_text(
        line(now - 7200, "两小时前") + line(now - 1810, "三十分多一点") + "  跟着旧的那行\n" + line(now - 1700, "还算"),
        "utf-8",
    )
    logfile.write_text(line(now - 60, "刚才") + "Traceback 跟着新的那行\n", "utf-8")

    async def main():
        async with mac.running():
            page = await mac.page()
            status, copied = await page.copy_log()
            assert status == 200
            await page.submit()
            await until(lambda: page.heard)
            return copied

    copied = asyncio.run(main())
    head, _, lines = copied.partition("\n\n")
    assert [part.split("：")[0] for part in head.splitlines()] == ["版本", "外壳构建号", "设备", "Mac", "白板", "时间"]
    for text in (lines, only(github)[1]["log.txt"].decode()):
        assert text.index("还算") < text.index("刚才") < text.index("Traceback 跟着新的那行")
        assert "两小时前" not in text and "三十分多一点" not in text and "跟着旧的那行" not in text


def test_a_report_written_while_the_ipad_was_away(mac, github, logfile):
    """离线时提交、三小时后连上：日志是提交之前三十分钟的。iPad 的钟快一天也不要紧。"""
    now = mac.clock.now
    sent = now - 3 * 3600
    logfile.write_text(
        line(sent - 1900, "太早") + line(sent - 600, "当时") + line(sent + 60, "提交之后") + line(now - 60, "刚才"),
        "utf-8",
    )
    ipad_clock = 86400

    async def main():
        async with mac.running():
            pad = await mac.ipad()
            times = {"submitted_at": (sent + ipad_clock) * 1000, "sent_at": (now + ipad_clock) * 1000}
            assert (await pad.submit(**times))[0] == 200
            await until(lambda: pad.heard)

    asyncio.run(main())
    folder, files = only(github)
    log = files["log.txt"].decode()
    assert "当时" in log
    assert not any(word in log for word in ("太早", "提交之后", "刚才"))
    assert time.strftime("%Y%m%d-%H%M%S", time.localtime(sent)) in folder


def test_the_log_is_fixed_when_submitted(mac, github, logfile):
    github.online = False
    logfile.write_text(line(mac.clock.now - 60, "提交前"), "utf-8")

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
            github.online = True
            mac.clock.now += 6 * 3600
            with open(logfile, "a", encoding="utf-8") as handle:
                handle.write(line(mac.clock.now - 60, "六小时后"))
            await until(lambda: page.heard[-1]["state"] == "sent")

    asyncio.run(main())
    log = only(github)[1]["log.txt"].decode()
    assert "提交前" in log and "六小时后" not in log


def test_no_log_file_at_all(mac, github, monkeypatch):
    """从源码运行时不写日志文件：拷贝和提交照样能用。"""
    monkeypatch.setattr("whiteboard.recentlog._handler", lambda: None)

    async def main():
        async with mac.running():
            page = await mac.page()
            assert (await page.copy_log())[1].endswith("\n\n这段时间没有日志\n")
            await page.submit()
            await until(lambda: page.heard)

    asyncio.run(main())


# -------------------------------------------------------------------- 谁能用


def test_devices_that_are_not_connected_get_nothing(mac, github):
    async def main():
        async with mac.running():
            pad = await mac.ipad()
            assert (await pad.copy_log(model="iPad8,9"))[0] == 200
            stranger = Page(mac, pad.ws, "nobody", far=True)
            stranger._reader.cancel()
            for refused in (stranger.copy_log(), stranger.submit(), stranger.ask("GET", "/api/feedback/report-0001")):
                assert (await refused)[0] == 403
            await pad.close()
            await until(lambda: not mac.app[HUB_KEY].clients)
            assert (await pad.copy_log())[0] == 403, "断开以后也不行"

            again = await mac.ipad()
            assert (await again.copy_log())[0] == 200
            conn = mac.app[HUB_KEY].clients["ipad-page"]
            conn.principal = type(conn.principal)(None, False, "192.0.2.50", conn.principal.attrs)
            assert (await again.copy_log())[0] == 403, "编号是别的地址那台设备的"
        assert not mac.outbox.exists()

    asyncio.run(main())


def test_only_the_mac_sees_the_list_and_logs_in(mac, github):
    async def main():
        async with mac.running():
            pad = await mac.ipad()
            for method, path in (("GET", ""), ("POST", "/login"), ("POST", "/screen")):
                assert (await pad.ask(method, f"/api/feedback{path}"))[0] == 403

    asyncio.run(main())


def test_the_window_picture(mac):
    async def main():
        async with mac.running():
            page = await mac.page()
            assert await page.ask("POST", "/api/feedback/screen") == (200, PNG)
            mac.picture = None
            assert await page.ask("POST", "/api/feedback/screen") == (204, b"")

    asyncio.run(main())


# -------------------------------------------------------------------- 重复、写坏、存不下


def test_the_same_report_twice(mac, github):
    """回应没有送到，页面又交了一次；两次同时到也一样。"""
    github.online = False

    async def main():
        async with mac.running():
            page = await mac.page()
            answers = await asyncio.gather(*(page.submit() for _ in range(3)))
            assert [status for status, _ in answers] == [200] * 3
            assert len(await page.waiting()) == 1
            github.online = True
            mac.clock.now += 60
            await until(lambda: page.heard and page.heard[-1]["state"] == "sent")
            assert (await page.submit())[1] == {"id": "report-0001", "state": "sent"}
            assert await page.waiting() == []

    asyncio.run(main())
    assert len(github.folders()) == len(github.comments) == 1


def test_half_written_reports_are_not_sent(mac, github, tmp_path):
    """写到一半断电留下的、少了文件的，都不当成一份；别的照送。"""
    github.online = False

    async def leave_one():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)

    asyncio.run(leave_one())
    whole = mac.outbox / "report-0001"
    for name in (".new-abc", "report-0002", "report-0003", "report-0004"):
        shutil.copytree(whole, mac.outbox / name)
    os.utime(mac.outbox / ".new-abc", (0, 0))
    (mac.outbox / "report-0003" / "item.json").write_text('{"id": "repo')
    item = json.loads((whole / "item.json").read_text("utf-8"))
    (mac.outbox / "report-0004" / "item.json").write_text(json.dumps({**item, "id": "report-0004"}))
    (mac.outbox / "report-0004" / "screen.png").unlink()
    github.online = True

    async def restart():
        async with mac.running():
            page = await mac.page()
            assert len(await page.waiting()) <= 1
            await until(lambda: github.comments)

    asyncio.run(restart())
    assert len(github.folders()) == len(github.comments) == 1
    assert not (mac.outbox / ".new-abc").exists()


def test_quitting_between_delivered_and_deleted(mac, github, tmp_path):
    """送到了、记下了，还没删掉就退出：重启时直接删，不再问 GitHub，也不出现在列表里。"""
    left = tmp_path / "left"

    async def main():
        async with mac.running():
            page = await mac.page()
            github.held["look"] = threading.Event()
            await page.submit()
            shutil.copytree(mac.outbox / "report-0001", left)
            github.held.pop("look").set()
            await until(lambda: page.heard)
        shutil.copytree(left, mac.outbox / "report-0001")
        github.requests.clear()
        async with mac.running():
            page = await mac.page()
            assert await page.waiting() == []

    asyncio.run(main())
    assert github.requests == [] and not (mac.outbox / "report-0001").exists()


def test_killed_just_before_a_report_is_complete(tmp_path, monkeypatch):
    """几个文件都写好了、还没改名就被杀：不当成一份。改名是最后一步，它做完才算存下。"""
    outbox = feedback.Outbox(tmp_path / "feedback")
    item = feedback.new_item("report-0001", "写字时卡住了", "mac", 1e9, 1e9, ["report.md"])

    def killed(*_):
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(feedback.os, "replace", killed)
        with pytest.raises(SystemExit):
            outbox.save(item, {"report.md": b"x"})
    assert outbox.load() == []
    outbox.save(item, {"report.md": b"x"})
    assert outbox.load() == [item]


@pytest.mark.parametrize("code, answer", [(errno.ENOSPC, (507, "full")), (errno.EACCES, (500, "unwritable"))])
def test_the_page_is_told_when_it_could_not_be_saved(mac, github, monkeypatch, logfile, code, answer):
    """写到最后一个文件时出错：告诉页面没有存下，不留半份，之后还能再交。"""
    write = feedback._write

    def fails(path, data):
        if path.name == "item.json":
            raise OSError(code, os.strerror(code))
        write(path, data)

    async def main():
        async with mac.running():
            page = await mac.page()
            with monkeypatch.context() as patch:
                patch.setattr(feedback, "_write", fails)
                assert await page.submit() == (answer[0], {"error": answer[1]})
            assert os.listdir(mac.outbox) == [] and await page.waiting() == []
            assert (await page.submit())[0] == 200
            await until(lambda: github.comments)

    asyncio.run(main())
    assert "feedback.Outbox.save：反馈没有存下" in logfile.read_text("utf-8")


def test_a_folder_that_cannot_be_made(mac, github):
    mac.root.mkdir()
    mac.outbox.write_text("这里是一个文件")

    async def main():
        async with mac.running():
            page = await mac.page()
            assert await page.submit() == (500, {"error": "unwritable"})

    asyncio.run(main())


def test_there_is_a_limit(mac, github, monkeypatch):
    monkeypatch.setattr(feedback, "MAX_WAITING", 2)
    github.online = False

    async def main():
        async with mac.running():
            page = await mac.page()
            answers = [await page.submit(id=f"report-{n}000") for n in range(3)]
            assert [status for status, _ in answers] == [200, 200, 429]
            assert answers[2][1] == {"error": "too-many"}

    asyncio.run(main())


@pytest.mark.parametrize(
    "wrong",
    [
        {"text": " \n "},
        {"text": "字" * (feedback.MAX_TEXT + 1)},
        {"id": "../../etc"},
        {"id": "short"},
        {"screen": b"GIF89a"},
        {"submitted_at": 5},
        {"submitted_at": "x", "sent_at": 5},
        {"submitted_at": True, "sent_at": 5},
    ],
)
def test_bad_requests(mac, github, wrong):
    async def main():
        async with mac.running():
            page = await mac.page()
            assert (await page.submit(**wrong))[0] == 400
            assert await page.waiting() == []

    asyncio.run(main())
    assert not mac.outbox.exists()


def test_a_huge_picture_is_refused(mac, github, monkeypatch):
    monkeypatch.setattr(feedback, "MAX_SCREEN", 1000)

    async def main():
        async with mac.running():
            page = await mac.page()
            assert (await page.submit())[0] == 413

    asyncio.run(main())


def test_two_apps_share_the_folder(mac, github, logfile):
    """窗口和命令行各开着一个：重启时都看见同一份，也只送一次。"""
    github.online = False

    async def main():
        async with mac.running():
            page = await mac.page()
            await page.submit()
            await until(lambda: page.heard)
        github.online = True
        pipe = asyncio.subprocess.PIPE
        args = (sys.executable, "-c", LOCKER, str(mac.outbox / "report-0001"))
        other = await asyncio.create_subprocess_exec(*args, stdin=pipe, stdout=pipe)
        assert await other.stdout.readline() == b"locked\n"
        async with mac.running():
            page = await mac.page()
            await until(lambda: "正由另一个进程使用" in logfile.read_text("utf-8"))
            shutil.rmtree(mac.outbox / "report-0001")  # 另一个应用送完了
            other.stdin.close()
            await other.wait()
            mac.clock.now += 3600
            await until(lambda: page.heard)
            assert await page.waiting() == []

    asyncio.run(main())
    assert github.requests == [] and github.folders() == {}, "这一份归另一个应用送"


LOCKER = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX)
print("locked", flush=True)
sys.stdin.read()
"""


# -------------------------------------------------------------------- 令牌


def test_the_token_is_nowhere(mac, github, logfile):
    """日志、接口的返回、通知、存下的文件、GitHub 收到的内容里都搜不到令牌。"""
    seen = []

    async def main():
        async with mac.running():
            page = await mac.page()
            logfile.write_text(line(mac.clock.now - 5, f"Authorization: token {TOKEN} 和 {TOKEN}"), "utf-8")
            seen.append(repr(await page.copy_log()))
            assert "Authorization: token <令牌> 和 <令牌>" in seen[0]
            logfile.write_text(line(mac.clock.now - 5, f"旧的 {TOKEN}"), "utf-8")
            github.failing["look"] = (500, f"oops {TOKEN}")
            seen.append(repr(await page.submit(f"我贴了 {TOKEN}")))
            await until(lambda: page.heard)
            seen.append(repr(await page.ask("GET", "/api/feedback")))
            for path in mac.outbox.rglob("*"):
                if path.is_file():
                    seen.append(path.read_bytes().decode("utf-8", "replace"))
            del github.failing["look"]
            github.logged_in = False
            mac.clock.now += 60
            await until(lambda: page.heard[-1]["state"] == "login")
            seen.append(repr(await page.ask("POST", "/api/feedback/login")))
            github.approve_login()
            await until(lambda: page.heard[-1] == {"t": "feedback-login", "ok": True} or len(page.heard) > 3)
            await until(lambda: github.comments)
            seen.append(repr(page.heard))

    asyncio.run(main())
    seen += [repr(github.comments), only(github)[1]["log.txt"].decode(), only(github)[1]["report.md"].decode()]
    own = [text for text in logfile.read_text("utf-8").splitlines() if "旧的" not in text]
    assert own, "应用自己记的日志"
    assert not any(TOKEN in text for text in seen + own)
    assert not any(CODE in text for text in own), "验证码也不进日志"
