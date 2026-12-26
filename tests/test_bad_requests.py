"""别的设备发来的请求可以是任何样子：不合格的一律答 4xx，不能报 500。

例子来自 ``tools/explore/api.py``（按路由表造随机请求）；它找到的都在这里留一条。
"""

from __future__ import annotations

import asyncio
import json

import pytest
from inksync.models import sanitize_meta, sanitize_stroke
from inksync.server import PROTOCOL
from yarl import URL

from test_feedback import Mac

DEEP = b"[" * 100_000  # 不到 100 KB，解析时超过 Python 允许的嵌套层数
HUGE = 10**400  # JSON 里能写，放不进浮点数
JSON = {"Content-Type": "application/json"}
FORM = {"Content-Type": "multipart/form-data; boundary=b"}


def form(meta, before=b""):
    return b"--b\r\n" + before + b'Content-Disposition: form-data; name="meta"\r\n\r\n' + meta + b"\r\n--b--\r\n"


REPORT = {"id": "report-0001", "text": "写字时卡住了"}
REFUSED = {
    "export-deep": ("POST", "/api/export/main", DEEP, JSON),
    "export-dpi": ("POST", "/api/export/main", json.dumps({"format": "png", "dpi": HUGE}).encode(), JSON),
    "export-paper": ("POST", "/api/export/main", json.dumps({"format": "pdf", "paper": [HUGE, 2]}).encode(), JSON),
    "pages-deep": ("POST", "/api/board/main/pages", DEEP, JSON),
    "stage-deep": ("POST", "/api/doc/stage/gone", DEEP, JSON),
    "recording-deep": ("POST", "/api/recording", DEEP, JSON),
    "debug-deep": ("POST", "/api/debug", DEEP, JSON),
    "feedback-deep": ("POST", "/api/feedback", form(DEEP), FORM),
    "feedback-time": (
        "POST",
        "/api/feedback",
        form(json.dumps({**REPORT, "submitted_at": HUGE, "sent_at": 1}).encode()),
        FORM,
    ),
    "feedback-header": ("POST", "/api/feedback", form(json.dumps(REPORT).encode(), b"\xc3?\xc3: 1\r\n"), FORM),
    "profile-control": ("GET", "/profile.mobileconfig?host=mac%0E", None, {}),
    "profile-path": ("GET", "/profile.mobileconfig?host=mac.local/elsewhere", None, {}),
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_bad_request_is_refused(tmp_path, name):
    method, path, body, headers = REFUSED[name]

    async def main():
        async with Mac(tmp_path).running() as mac:
            response = await mac.http.request(method, path, data=body, headers=headers)
            return response.status, await response.text()

    status, text = asyncio.run(main())
    assert status == 400, (status, text[:200])


@pytest.mark.parametrize("name", ["a" * 300, "长" * 200, "%00x"], ids=["long", "long-zh", "null"])
@pytest.mark.parametrize("path", ["/inksync/{}", "/static/js/{}", "/apps/demo/{}", "/api/thumb/{}"])
def test_a_name_no_file_can_have_is_not_found(tmp_path, path, name):
    """文件系统放不下的名字，查一下就报错；它一定不存在，和别的找不到的一样答 404。"""

    async def main():
        async with Mac(tmp_path).running() as mac:
            app = mac.root / "data" / "apps" / "demo"
            app.mkdir(parents=True)
            (app / "index.html").write_text("demo", "utf-8")
            assert (await mac.http.get("/apps/demo/")).status == 200
            return (await mac.http.get(URL(path.format(name), encoded="%" in name))).status

    assert asyncio.run(main()) == 404


def test_a_message_nested_too_deep_does_not_drop_the_connection(tmp_path):
    async def main():
        async with Mac(tmp_path).running() as mac:
            ws = await mac.http.ws_connect("/ws")
            await ws.send_str(DEEP.decode())
            await ws.send_json({"t": "hello", "id": "ipad-1", "role": "ipad", "device": "iPad"})
            message = await ws.receive(timeout=10)
            return message.type.name

    assert asyncio.run(main()) == "TEXT"


# 一笔里坏了的一项，和收下后它应该是什么
BAD_FIELDS = {"width": ({"w": HUGE}, {"w": 3.0}), "group": ({"grp": "\ud800"}, {})}


@pytest.mark.parametrize("name", BAD_FIELDS)
def test_a_stroke_with_one_bad_field_is_kept(tmp_path, name):
    """线宽、组号坏了的一笔照样收下，坏的那一项不要：拒收的话，写的字就没了。"""
    bad, good = BAD_FIELDS[name]
    stroke = {"id": "s-1", "tool": "pen", "color": "#1b1b1f", "w": 3, "p": [1, 1, 0.5, 9, 9, 0.5], **bad}
    kept = sanitize_stroke(stroke)
    assert kept is not None and kept["p"] == [1, 1, 0.5, 9, 9, 0.5]
    assert {key: kept[key] for key in good} == good and "grp" not in kept


def test_an_operation_with_a_broken_epoch_is_still_taken(tmp_path):
    """编号认不出来就当成别处来的，这一笔照收。"""

    async def main():
        async with Mac(tmp_path).running() as mac:
            ws = await mac.http.ws_connect("/ws")
            await ws.send_json({"t": "hello", "v": PROTOCOL, "client": "ipad-1", "device": "ipad"})
            board = (await ws.receive_json(timeout=10))["board"]
            stroke = {"id": "s-1", "tool": "pen", "color": "#1b1b1f", "w": 3, "p": [1, 1, 0.5, 9, 9, 0.5]}
            message = {"t": "op", "cid": "c-1", "op": {"op": "add", "strokes": [stroke]}, "epoch": "a.1.\ud800-b"}
            await ws.send_json({**message, "board": board["id"] if isinstance(board, dict) else board})
            while True:
                answer = await ws.receive_json(timeout=10)
                if answer["t"] == "ack":
                    return answer

    answer = asyncio.run(main())
    assert "rejected" not in answer and answer["seq"] > 0


@pytest.mark.parametrize("field", ["created", "updated"])
@pytest.mark.parametrize("value", [HUGE, "Infinity", "NaN", None, []], ids=["huge", "inf", "nan", "none", "list"])
def test_a_board_keeps_its_dates_as_numbers(field, value):
    """存进文件、发给页面的都是 JSON，里面不能有 Infinity 和 NaN：浏览器整条读不了。"""
    meta = sanitize_meta({"id": "board000001", "name": "练习", field: value})
    json.dumps(meta, allow_nan=False)


@pytest.mark.parametrize("host", ["mac.local", "192.168.1.20", "[fe80::1]", "书房的-mac.local"])
def test_an_ordinary_address_goes_into_the_profile(tmp_path, host):
    async def main():
        async with Mac(tmp_path).running() as mac:
            response = await mac.http.get("/profile.mobileconfig", params={"host": host})
            return response.status, (await response.read()).decode("utf-8")

    status, body = asyncio.run(main())
    assert status == 200 and f"http://{host}:" in body


def test_the_name_of_this_computer_is_not_refused(tmp_path, monkeypatch):
    """本机的名字是系统给的，样子特别也照用：取不到描述文件，iPad 就装不上。"""
    monkeypatch.setattr("whiteboard.netinfo.local_hostname", lambda: "Mac & co.local")

    async def main():
        async with Mac(tmp_path).running() as mac:
            return (await mac.http.get("/profile.mobileconfig")).status

    assert asyncio.run(main()) == 200
