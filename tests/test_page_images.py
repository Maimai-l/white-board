"""页图的地址带着渲染方式的版本（033 的「B11 的旧图」）：应用更新、画法变了，每台设备自己取新图。

浏览器把页图存一年，地址不变就不再来要。版本只加在发给页面的消息里：白板文件、内存里的元数据都不变，
旧版本的应用照样打得开同一个文件。
"""

import copy
import io
import re

from tests.test_export import Image, make_client, run
from tests.test_export_odd_pages import MEDIA, import_pdf, raw_pdf
from tests.test_server import _receive, hello, hello_v2, stroke
from whiteboard import models
from whiteboard.server import HUB_KEY
from whiteboard.store import BoardStore

PDF = raw_pdf(MEDIA, MEDIA)


def addresses(board):
    return [layer["src"] for layer in board["layers"] if "src" in layer]


def assert_versioned(board, pages=(0, 1)):
    got = addresses(board)
    want = [f"/api/doc/{board['id']}/{page}?w={{w}}&v={models.DOC_RENDER}" for page in pages]
    assert got == want


async def op(ws, cid, body):
    await ws.send_json({"t": "op", "cid": cid, "op": body})
    return await _receive(ws, "ack")


def on_disk(app, board_id):
    """存盘以后，文件里的元数据。"""
    app[HUB_KEY].core.save_all()
    meta, _strokes, problem = BoardStore(app[HUB_KEY].store.data_dir).open_board(board_id)
    assert problem is None
    return meta


def test_every_way_a_page_gets_the_board_has_the_version(tmp_path):
    """打开、断线重连、换白板、刷白板列表、别的设备改了背景：哪一种来的地址都一样，不然页面会来回重取。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, PDF)
            ws = await client.ws_connect("/ws")
            init = await hello_v2(ws, "pad")
            assert_versioned(init["board"])
            other = await client.ws_connect("/ws")
            await hello_v2(other, "mac")

            ack = await op(other, "c1", {"op": "meta", "meta": {"background": {"pattern": "dots"}}})
            assert_versioned(ack["op"]["meta"])
            assert_versioned((await _receive(ws, "op"))["op"]["meta"])
            await op(other, "c2", {"op": "add", "strokes": [stroke()]})

            again = await client.ws_connect("/ws")
            sync = await hello_v2(again, "pad-2", board=board_id, since=init["seq"], epoch=init["epoch"])
            assert sync["t"] == "sync"
            assert_versioned(sync["board"])
            (meta,) = [item["meta"] for item in sync["ops"] if item["op"] == "meta"]
            assert_versioned(meta)

            await other.send_json({"t": "rename", "board": board_id, "name": "讲义"})
            while (message := await _receive(ws, "boards"))["board"]["name"] != "讲义":
                pass
            assert_versioned(message["board"])
            await other.send_json({"t": "newboard"})
            assert (await _receive(ws, "switch"))["board"]["id"] != board_id
            await other.send_json({"t": "sel", "board": board_id})
            assert_versioned((await _receive(ws, "switch"))["board"])
            for conn in (ws, other, again):
                await conn.close()

    run(main())


def test_the_version_is_never_saved(tmp_path):
    """旧白板在新版本里打开、写字、撤销、改背景、插一页空白、复制，再把收到的图层原样发回去：文件里的地址都没有版本。"""

    async def main():
        async with make_client(tmp_path) as (client, app):
            hub = app[HUB_KEY]
            board_id = await import_pdf(client, PDF)
            plain = [f"/api/doc/{board_id}/{page}?w={{w}}" for page in (0, 1)]
            before = copy.deepcopy(hub.core.board_meta(board_id))
            assert addresses(before) == plain == addresses(on_disk(app, board_id))

            ws = await client.ws_connect("/ws")
            init = await hello_v2(ws, "mac")
            assert_versioned(init["board"])
            assert hub.core.board_meta(board_id) == before  # 发出去的是另一份
            await op(ws, "c1", {"op": "add", "strokes": [stroke()]})
            await op(ws, "c2", {"op": "remove", "ids": ["s1"]})
            await op(ws, "c3", {"op": "meta", "meta": {"background": {"pattern": "dots"}}})
            assert addresses(on_disk(app, board_id)) == plain

            # 会改图层的使用者：读出来、挪一下、整份发回去。离线时攒着的也走这里
            layers = [dict(layer, x=5) for layer in init["board"]["layers"]]
            ack = await op(ws, "c4", {"op": "meta", "meta": {"layers": layers}})
            assert "rejected" not in ack
            assert_versioned(ack["op"]["meta"])
            assert addresses(hub.core.board_meta(board_id)) == plain == addresses(on_disk(app, board_id))
            assert on_disk(app, board_id)["layers"][0]["x"] == 5

            await client.post(f"/api/board/{board_id}/pages", json={"action": "insert-after", "page": 0})
            assert_versioned((await _receive(ws, "switch"))["board"])
            assert addresses(on_disk(app, board_id)) == plain

            await ws.send_json({"t": "duplicate", "board": board_id})
            boards = (await _receive(ws, "boards"))["boards"]
            (copied,) = [b["id"] for b in boards if b["id"] != board_id and "doc" in b["data"]]
            assert addresses(on_disk(app, copied)) == [src.replace(board_id, copied) for src in plain]
            await ws.close()

            for path in hub.store.data_dir.rglob("*"):  # 索引、名单这些别的文件里也没有
                if path.is_file() and path.suffix != ".wbz":
                    assert not re.search(rb"[&?]v=\d", path.read_bytes()), path

    run(main())


def test_only_page_images_change(tmp_path):
    """图片做的文档板用自己的版本号；别的图片层地址不变；已经带着别的参数、旧版本号的，拼出来也对。"""

    async def main():
        async with make_client(tmp_path) as (client, app):
            picture = io.BytesIO()
            Image.new("RGB", (400, 300), "white").save(picture, "PNG")
            made = await client.post("/api/doc?name=photo.png", data=picture.getvalue())
            photo = (await made.json())["board"]["id"]
            ws = await client.ws_connect("/ws")
            init = await hello_v2(ws, "mac")
            assert addresses(init["board"]) == [f"/api/doc/{photo}/0?w={{w}}&v={models.IMAGE_RENDER}"]

            board_id = await import_pdf(client, PDF)
            await _receive(ws, "switch")
            sources = {
                "/static/q.png?v=7": "/static/q.png?v=7",
                f"/api/doc/{board_id}/0": f"/api/doc/{board_id}/0?v=N",
                f"/api/doc/{board_id}/0?a=1&w={{w}}": f"/api/doc/{board_id}/0?a=1&w={{w}}&v=N",
                f"/api/doc/{board_id}/0?v=1&w={{w}}&dv=3": f"/api/doc/{board_id}/0?w={{w}}&dv=3&v=N",
            }
            layers = [{"src": src, "x": 0, "y": 0, "width": 100} for src in sources]
            ack = await op(ws, "c1", {"op": "meta", "meta": {"layers": layers}})
            want = [src.replace("v=N", f"v={models.DOC_RENDER}") for src in sources.values()]
            assert addresses(ack["op"]["meta"]) == want
            assert addresses(on_disk(app, board_id)) == [
                "/static/q.png?v=7",
                f"/api/doc/{board_id}/0",
                f"/api/doc/{board_id}/0?a=1&w={{w}}",
                f"/api/doc/{board_id}/0?w={{w}}&dv=3",
            ]
            # 写坏的照样拒掉
            for bad in (7, [7], [{"src": 7, "width": 100}], {"a": 1}):
                ack = await op(ws, f"c-{bad}", {"op": "meta", "meta": {"layers": bad}})
                assert ack["rejected"] == "invalid"
            await ws.close()

    run(main())


def test_both_addresses_give_the_page_and_the_old_picture_is_not_confirmed(tmp_path, monkeypatch):
    """不带版本的旧地址（升级时还开着的旧页面）照样有图；换了画法之后，不能说「你那张没变」。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, PDF)
            url = f"/api/doc/{board_id}/0?w=200"
            old = await client.get(url)
            new = await client.get(f"{url}&v={models.DOC_RENDER}")
            assert old.status == new.status == 200
            assert await old.read() == await new.read()
            tag = {"If-None-Match": old.headers["ETag"]}
            assert (await client.get(url, headers=tag)).status == 304
            monkeypatch.setattr(models, "DOC_RENDER", models.DOC_RENDER + 1)
            assert (await client.get(url, headers=tag)).status == 200

    run(main())


def test_a_page_from_before_1_1_gets_what_it_always_got(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, app):
            board_id = await import_pdf(client, PDF)
            ws = await client.ws_connect("/ws")
            init = await hello(ws, "ipad", client_id="old")
            assert init["board"] == models.to_v1(app[HUB_KEY].core.board_meta(board_id))
            assert init["board"]["doc"]["pages"] == [[400.0, 600.0]] * 2
            await ws.close()

    run(main())
