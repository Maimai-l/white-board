"""``GET /api/doc/<白板>/original``：iPad App 存下 PDF 原件，Mac 不在时自己画页（docs/ipad-shell.md 第 13 节）。"""

from tests.test_export import make_client, run
from tests.test_export_odd_pages import MEDIA, import_pdf, raw_pdf
from tests.test_server import hello_v2
from whiteboard.server import HUB_KEY

PDF = raw_pdf(MEDIA, MEDIA)


def test_the_original_comes_back_byte_for_byte(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, _app):
            board = await import_pdf(client, PDF)
            answer = await client.get(f"/api/doc/{board}/original")
            assert answer.status == 200
            assert await answer.read() == PDF
            # 不让浏览器当成网页或文档打开
            assert answer.headers["Content-Type"] == "application/octet-stream"
            assert answer.headers["X-Content-Type-Options"] == "nosniff"

    run(main())


def test_a_board_without_an_original_or_with_a_lost_one_has_none(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, app):
            store = app[HUB_KEY].store
            plain = app[HUB_KEY].current_id
            assert (await client.get(f"/api/doc/{plain}/original")).status == 404
            assert (await client.get("/api/doc/gone/original")).status == 404
            board = await import_pdf(client, PDF)
            store.doc_path(board).unlink()
            assert (await client.get(f"/api/doc/{board}/original")).status == 404

    run(main())


def test_pages_come_from_the_same_board_after_the_original_was_read(tmp_path):
    """这条地址不能被「第几页」那条抢走，反过来也一样。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board = await import_pdf(client, PDF)
            ws = await client.ws_connect("/ws")
            await hello_v2(ws, "pad")
            assert (await client.get(f"/api/doc/{board}/original")).status == 200
            page = await client.get(f"/api/doc/{board}/1?w=320")
            assert page.status == 200 and page.headers["Content-Type"].startswith("image/")

    run(main())
