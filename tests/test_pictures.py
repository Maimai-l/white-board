"""图片这种内容的数据：字段的校验和存取、旧版本页面发来的、图片文件的收和看、上传接口。
怎么画、怎么导出在 test_picture_export.py，文件的去留在 test_picture_keep.py，页面在 e2e/test_pictures.py。"""

from __future__ import annotations

import asyncio
import io
import json
import random
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer
from picture_help import BLUE, GREEN, RED, YELLOW, encoded, near, picture, premultiplied_grey, quarters
from PIL import Image

from inksync import codec, models
from inksync.hub import BoardRuntime
from whiteboard import docproc, docworker, netinfo, picturefiles, pictures, pictureworker
from whiteboard.config import Config
from whiteboard.docworker import DocError
from whiteboard.picturefiles import PictureFiles
from whiteboard.routes import pictures as picture_routes
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore

SRC = "0123456789" * 4
INK = {"id": "ink", "tool": "pen", "color": "#000000", "w": 4, "p": [0, 0, 1, 50, 0, 1]}


# ---------------------------------------------------------------- 字段


def test_a_picture_is_saved_and_read_back_whole(tmp_path):
    whole = picture(SRC, crop=(10, 20, 30.5, 0), rot=3)
    strokes = [{**models.sanitize_stroke(one), "n": i} for i, one in enumerate([INK, whole])]
    store = BoardStore(tmp_path).core
    store.write_file(models.new_board_meta("b1", {}), strokes)
    _, back, problem = store.read_file("b1")
    assert problem is None and back == strokes
    assert {key: back[1][key] for key in ("src", "size", "crop", "rot")} == {
        "src": SRC,
        "size": [400, 200],
        "crop": [10, 20, 30.5, 0],
        "rot": 3,
    }
    assert json.loads(zlib.decompress(store.board_path("b1").read_bytes()))["v"] == 4


def test_a_board_without_pictures_keeps_the_older_file_version(tmp_path):
    store = BoardStore(tmp_path).core
    store.write_file(models.new_board_meta("b1", {}), [{**models.sanitize_stroke(INK), "n": 0}])
    assert json.loads(zlib.decompress(store.board_path("b1").read_bytes()))["v"] == 2


@pytest.mark.parametrize(
    "change",
    [
        {"src": None},
        {"src": "../../../etc/passwd"},
        {"src": SRC[:-1]},
        {"src": SRC.replace("1", "A")},
        {"src": SRC + "\n"},
        {"size": None},
        {"size": [400]},
        {"size": [400.5, 200]},
        {"size": [True, 200]},
        {"size": [0, 200]},
        {"size": [pictures.MAX_SIDE + 1, 1]},
        {"size": [20_000, 20_000]},
        {"crop": [0, 0, 0]},
        {"crop": [-1, 0, 0, 0]},
        {"crop": [200, 0, 200, 0]},
        {"crop": [float("nan"), 0, 0, 0]},
        {"crop": "x"},
        {"rot": 4},
        {"rot": -1},
        {"rot": 1.5},
        {"rot": True},
        {"p": [0, 0, 0]},
        {"p": [0, 0, 0, 200, 100, 0, 1, 1, 1]},
        {"p": [200, 100, 0, 0, 0, 0]},
        {"p": [0, 0, 0, 0, 0, 0]},
        {"p": [0, 0, 0, 200, float("inf"), 0]},
        {"p": [0, 0, 0, 1e300, 5e299, 0]},
        {"p": [0, 0, 0, 200, 103, 0]},  # 压扁、拉长的
        {"rot": 1},  # 转了，外框没有跟着换宽高
        {"crop": [100, 0, 0, 0]},  # 裁了，外框没有跟着变窄
    ],
)
def test_a_picture_that_makes_no_sense_is_refused(change):
    assert models.sanitize_stroke(picture(SRC)) is not None
    assert models.sanitize_stroke({**picture(SRC), **change}) is None


def test_a_picture_that_was_accepted_can_always_be_read_back():
    """文件里的坐标取整到 1/8。收下时合格、读出来不合格的话，整块白板会变成只读。"""
    dice = random.Random(35)
    accepted = 0
    for _ in range(4000):
        size = (dice.randint(1, 4000), dice.randint(1, 4000))
        crop = [dice.random() * side * 0.45 for side in (*size, *size)] if dice.random() < 0.5 else None
        at = (dice.uniform(-1e5, 1e5), dice.uniform(-1e5, 1e5))
        raw = picture(
            SRC, size, at, dice.choice([0.001, 0.01, 0.1, 1, 9]) * dice.random(), crop=crop, rot=dice.randint(0, 3)
        )
        raw["p"][3] += dice.uniform(-0.6, 0.6)
        clean = models.sanitize_stroke(raw)
        if clean is None:
            continue
        accepted += 1
        stored = codec.decode_points_b64(codec.encode_points_b64(clean["p"]))
        assert models.sanitize_stroke({**clean, "p": stored}) is not None, raw
    assert accepted > 1000


@pytest.mark.parametrize("rot", range(4))
@pytest.mark.parametrize("crop", [None, (40, 10, 100, 30)])
def test_the_matrix_puts_the_cropped_part_exactly_in_the_frame(rot, crop):
    one = picture(SRC, crop=crop, rot=rot)
    a, b, c, d, e, f = pictures.matrix(one)
    left, top, right, bottom = crop or (0, 0, 0, 0)
    corners = [(left, top), (400 - right, 200 - bottom)]
    seen = [(a * x + c * y + e, b * x + d * y + f) for x, y in corners]
    x0, y0, x1, y1 = pictures.bounds(one)
    assert sorted(x for x, _ in seen) == pytest.approx([x0, x1])
    assert sorted(y for _, y in seen) == pytest.approx([y0, y1])
    # 原图的左上角顺时针转到了哪个角上
    assert seen[0] == pytest.approx([(x0, y0), (x1, y0), (x1, y1), (x0, y1)][rot])


# ---------------------------------------------------------------- 1.3.3 的页面发来的


def bare(stroke, **changes):
    """1.3.3 的页面发来的样子：不认识图片，只带笔迹也有的几项。"""
    return {**{key: stroke[key] for key in ("id", "tool", "color", "w", "p", "dev") if key in stroke}, **changes}


def board_with_a_picture(*more):
    runtime = BoardRuntime(models.new_board_meta("b1", {}), [])
    whole = picture(SRC, crop=(10, 0, 0, 0), rot=1)
    assert runtime.apply({"op": "add", "strokes": [whole, *more]})[1] is None
    return runtime, runtime.strokes["pic"]


def test_a_page_that_does_not_know_pictures_moves_one_without_losing_it():
    runtime, before = board_with_a_picture(INK)
    p = [value + (10 if at % 3 == 0 else 0) for at, value in enumerate(before["p"])]
    op, reason = runtime.apply({"op": "update", "strokes": [bare(before, p=p), {**INK, "color": "#ff0000"}]})
    assert reason is None and len(op["strokes"]) == 2
    assert runtime.strokes["pic"] == {**before, "p": p}


@pytest.mark.parametrize("away", [{"op": "remove", "ids": ["pic", "ink"]}, {"op": "clear"}])
def test_undo_on_a_page_that_does_not_know_pictures_brings_the_picture_back(away):
    runtime, before = board_with_a_picture(INK)
    runtime.apply(away)
    assert not runtime.strokes
    op, reason = runtime.apply({"op": "restore", "strokes": [bare({**before}), INK]})
    assert reason is None and len(op["strokes"]) == 2
    assert {**runtime.strokes["pic"], "n": 0} == {**before, "n": 0}


def test_a_bare_picture_nobody_remembers_stays_with_the_page_that_sent_it():
    """应用重启过：没有原来的可补。回 error，页面自己留着；和别的一起来的先拆开。"""
    runtime = BoardRuntime(models.new_board_meta("b1", {}), [])
    lost = bare(picture(SRC))
    assert runtime.apply({"op": "restore", "strokes": [lost]}) == (None, "error")
    assert runtime.apply({"op": "restore", "strokes": [lost, INK]}) == (None, "invalid")
    assert not runtime.strokes


def test_taking_off_the_crop_and_the_turn_is_not_mistaken_for_a_lost_field():
    runtime, before = board_with_a_picture()
    plain = {**picture(SRC), "n": before["n"]}
    runtime.apply({"op": "update", "strokes": [plain]})
    assert "crop" not in runtime.strokes["pic"] and "rot" not in runtime.strokes["pic"]


# ---------------------------------------------------------------- 图片文件


@pytest.fixture
def files(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    return PictureFiles(folder)


def seen(files, src, span=4096):
    body, content_type = files.view(src, span)
    image = Image.open(io.BytesIO(body))
    image.load()
    assert image.get_format_mimetype() == content_type
    return image


@pytest.mark.parametrize(
    "fmt, suffix",
    [
        ("PNG", ".png"),
        ("JPEG", ".jpg"),
        ("MPO", ".jpg"),
        ("GIF", ".gif"),
        ("WEBP", ".webp"),
        ("BMP", ".bmp"),
        ("TIFF", ".tif"),
    ],
)
def test_every_kind_of_picture_is_kept_as_it_came(files, fmt, suffix):
    body = encoded(quarters(), fmt)
    done = files.add(body)
    assert done == {"src": picturefiles.name_of(body), "width": 400, "height": 200}
    assert files.path(done["src"]).suffix == suffix and files.path(done["src"]).read_bytes() == body
    shown = seen(files, done["src"])
    assert shown.size == (400, 200)
    for at, color in zip([(50, 50), (350, 50), (50, 150), (350, 150)], (RED, GREEN, BLUE, YELLOW)):
        assert near(shown.convert("RGB").getpixel(at), color)


def test_the_same_picture_is_kept_once(files):
    body = encoded(quarters())
    first, second = files.add(body), files.add(body)
    assert first == second and len(list(files.folder.iterdir())) == 1
    files.add(encoded(quarters(402, 200)))
    assert len(list(files.folder.iterdir())) == 2


@pytest.mark.parametrize("turn", range(1, 9))
def test_a_photo_is_shown_the_way_it_was_taken(files, turn):
    upright = quarters()
    back = {
        1: None,
        2: Image.Transpose.FLIP_LEFT_RIGHT,
        3: Image.Transpose.ROTATE_180,
        4: Image.Transpose.FLIP_TOP_BOTTOM,
        5: Image.Transpose.TRANSPOSE,
        6: Image.Transpose.ROTATE_90,
        7: Image.Transpose.TRANSVERSE,
        8: Image.Transpose.ROTATE_270,
    }[turn]
    exif = Image.Exif()
    exif[0x0112] = turn
    stored = upright if back is None else upright.transpose(back)
    done = files.add(encoded(stored, "JPEG", exif=exif, quality=95))
    assert (done["width"], done["height"]) == (400, 200)
    for span, size in ((4096, (400, 200)), (200, (245, 122))):  # 2:1 的和 200×150 的一样多像素
        shown = seen(files, done["src"], span).convert("RGB")
        width, height = shown.size
        assert (width, height) == size
        assert near(shown.getpixel((width // 8, height // 8)), RED), turn
        assert near(shown.getpixel((width * 7 // 8, height // 8)), GREEN), turn


def test_see_through_parts_stay_see_through_and_a_moving_picture_stands_still(files):
    image = quarters(mode="RGBA", colors=((224, 40, 40, 255), (0, 0, 0, 0), (0, 0, 0, 0), (40, 70, 220, 128)))
    shown = seen(files, files.add(encoded(image))["src"], 200)
    assert shown.mode == "RGBA" and shown.getpixel((150, 25))[3] == 0 and shown.getpixel((150, 75))[3] == 128
    frames = [quarters(), quarters(colors=(BLUE,) * 4)]
    moving = encoded(frames[0], "GIF", save_all=True, append_images=frames[1:], duration=50)
    shown = seen(files, files.add(moving)["src"])
    assert getattr(shown, "n_frames", 1) == 1 and near(shown.convert("RGB").getpixel((50, 50)), RED)


def test_a_photo_of_tens_of_megapixels_is_shown_smaller(files):
    big = encoded(quarters(8000, 6000), "JPEG", quality=60)
    done = files.add(big)
    assert (done["width"], done["height"]) == (8000, 6000)
    assert files.path(done["src"]).read_bytes() == big, "原图一直留着"
    assert seen(files, done["src"], 1024).size == (1024, 768)
    assert seen(files, done["src"], 99999).size == (4096, 3072)


def test_a_long_screenshot_is_shown_wide_enough_to_read(files):
    # 以前只限制长边：1170×16000 缩到长边 4096，只剩 300 宽，屏幕上的字全是糊的
    done = files.add(encoded(quarters(1170, 16000)))
    width, height = seen(files, done["src"]).size
    assert width > 900 and abs(width / height - 1170 / 16000) < 0.001
    assert width * height <= 4096 * 4096 * 3 / 4 + 4096, "占的内存不超过一张 4:3 的照片"
    # 再长也到显卡贴图的上限为止
    assert seen(files, files.add(encoded(quarters(200, 50000)))["src"]).size == (66, 16384)


# 页面按这个算法挑要哪一档，tests/js/picture-files.test.mjs 里是同一张表
@pytest.mark.parametrize(
    "size, span, scale",
    [
        ((8000, 6000), 1024, 0.128),
        ((6000, 6000), 4096, 0.682667),
        ((1170, 16000), 4096, 0.819856),
        ((16000, 1170), 1280, 0.256205),
        ((200, 50000), 4096, 0.32768),
        ((400, 200), 4096, 1),
    ],
)
def test_the_page_and_the_server_agree_on_the_size(size, span, scale):
    assert pictureworker.view_scale(*size, span) == pytest.approx(scale, abs=1e-6)


def test_sixteen_bit_and_cmyk_pictures_keep_their_brightness(files):
    gray = Image.new("I;16", (20, 10), 0x8000)
    assert abs(seen(files, files.add(encoded(gray))["src"]).convert("L").getpixel((5, 5)) - 128) <= 1
    cmyk = encoded(quarters().convert("CMYK"), "JPEG", quality=95)
    assert near(seen(files, files.add(cmyk)["src"]).convert("RGB").getpixel((50, 50)), RED, 40)


def png_claiming(width, height):
    """文件头说自己有这么大的 PNG，里面几乎没有东西。"""

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\0" * 1000))
        + chunk(b"IEND", b"")
    )


@pytest.mark.parametrize(
    "body, why",
    [
        (b"", "图片文件为空"),
        (b"%PDF-1.4 not a picture", "不支持这种图片"),
        (b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n", "不支持这种图片"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "不支持这种图片"),
        (b"\x89PNG\r\n\x1a\n" + b"rubbish" * 40, "无法打开这张图片|不支持这种图片"),
        (b"\xff\xd8\xff" + b"rubbish" * 40, "无法打开这张图片|不支持这种图片"),
        (encoded(quarters(), "JPEG")[:-900], "无法打开这张图片"),
        (encoded(Image.effect_noise((300, 300), 90))[:5000], "无法打开这张图片"),
        (png_claiming(50_000, 50_000), "超过 12000 万像素"),
        (png_claiming(2_000_000_000, 1), "边长超过 50000 像素"),
        (png_claiming(3000, 3000), "无法打开这张图片"),
    ],
)
def test_what_is_not_a_usable_picture_is_refused(files, body, why):
    with pytest.raises(DocError, match=why):
        files.add(body)
    assert not list(files.folder.iterdir()), "拒绝的不留在目录里"


def test_a_picture_that_kills_the_process_reading_it_does_not_take_the_app_with_it(files, monkeypatch):
    def gone(*args, **kwargs):
        raise docproc.WorkerGone("memory", op="picture_check")

    monkeypatch.setattr(docproc, "call", gone)
    with pytest.raises(DocError, match="^图片太大"):
        files.add(encoded(quarters()))
    assert not list(files.folder.iterdir())


def test_a_picture_that_did_not_arrive_whole_is_refused(files):
    body = encoded(quarters())
    with pytest.raises(DocError, match="没有传完整"):
        files.add(body[:-10], expected=picturefiles.name_of(body))
    assert files.add(body, expected=picturefiles.name_of(body))["src"] == picturefiles.name_of(body)


def test_every_picture_that_is_accepted_can_be_shown(files):
    """macOS 自己存的灰度图透明度是乘进去的：收下了就要画得出来。"""
    done = files.add(premultiplied_grey())
    body, kind = files.view(done["src"], 640)
    shown = Image.open(io.BytesIO(body))
    assert kind == "image/png" and shown.convert("RGBA").getpixel((5, 5))[3] == 200


def test_a_picture_that_breaks_the_code_reading_it_is_refused_like_any_other(files, monkeypatch, caplog):
    """没料到的异常：说这张不行、记下日志，不能抛到外面。"""

    def surprised(image):
        raise ValueError("没见过这种")

    monkeypatch.setattr(pictureworker, "_plain", surprised)
    path = files.folder / "a.png"
    path.write_bytes(encoded(quarters()))
    task = SimpleNamespace(at=lambda page: None)
    for work, args in (
        ("picture_check", {}),
        ("picture_view", {"out": str(files.folder / "out"), "span": 640}),
        ("picture_embed", {"folder": str(files.folder)}),
    ):
        with pytest.raises(DocError, match="无法打开这张图片"):
            docworker.OPS[work](task, path=str(path), **args)
        assert work in caplog.text and "没见过这种" in caplog.text
        caplog.clear()


HEIC = b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + b"\0" * 40


def fake_sips(tmp_path, body):
    """冒充 macOS 的 sips：测试机、CI 上没有它，也没有能解 HEIC 的库。"""
    picture_file, script = tmp_path / "converted", tmp_path / "sips"
    picture_file.write_bytes(encoded(quarters(), "JPEG"))
    script.write_text(body.replace("CONVERTED", str(picture_file)))
    script.chmod(0o755)
    return script


def test_heic_is_turned_into_jpeg_by_macos(files, tmp_path, monkeypatch):
    script = '#!/bin/sh\nif [ "$1" = -g ]; then echo "  pixelWidth: 400"; echo "  pixelHeight: 200"; exit; fi\n'
    script += 'for last; do :; done\ncp CONVERTED "$last"\n'
    monkeypatch.setattr(picturefiles, "SIPS", fake_sips(tmp_path, script))
    done = files.add(HEIC)
    assert (done["width"], done["height"]) == (400, 200) and files.path(done["src"]).suffix == ".jpg"


@pytest.mark.parametrize(
    "script, why",
    [
        (None, "请先将 HEIC 图片转换为 JPEG"),
        ("#!/bin/sh\nexit 1\n", "无法打开这张图片"),
        ("#!/bin/sh\necho nothing\n", "无法打开这张图片"),
        ('#!/bin/sh\necho "pixelWidth: 40000"; echo "pixelHeight: 40000"\n', "超过 12000 万像素"),
    ],
)
def test_heic_that_cannot_be_turned_into_jpeg_is_refused(files, tmp_path, monkeypatch, script, why):
    monkeypatch.setattr(picturefiles, "SIPS", fake_sips(tmp_path, script) if script else Path("/no/such/sips"))
    with pytest.raises(DocError, match=why):
        files.add(HEIC)
    assert not list(files.folder.iterdir())


# ---------------------------------------------------------------- 接口


def served(tmp_path, go):
    async def main():
        config = Config(path=tmp_path / "config.json")
        config.data_dir = tmp_path / "data"
        app = create_app(config, BoardStore(config.data_dir))
        async with TestClient(TestServer(app)) as client:
            return await go(client)

    return asyncio.run(main())


def test_uploading_and_showing_a_picture(tmp_path):
    body = encoded(quarters())
    src = picturefiles.name_of(body)

    async def go(client):
        early = await client.get(f"/api/pictures/{src}?w=1024")
        assert early.status == 404 and early.headers["Cache-Control"] == "no-store", "还没到的不能被缓存"
        done = await client.post(f"/api/pictures?src={src}", data=body)
        assert done.status == 200 and await done.json() == {"src": src, "width": 400, "height": 200}
        shown = await client.get(f"/api/pictures/{src}?w=1024")
        assert shown.status == 200 and "immutable" in shown.headers["Cache-Control"]
        assert shown.headers["X-Content-Type-Options"] == "nosniff"
        assert Image.open(io.BytesIO(await shown.read())).size == (400, 200)
        for bad, status in ((f"{src}?w=x", 400), ("..%2F..%2Fspace.json", 404), (src.upper(), 404), (src[:-1], 404)):
            assert (await client.get(f"/api/pictures/{bad}")).status == status, bad
        half = await client.post(f"/api/pictures?src={src}", data=body[:50])
        assert half.status == 400 and await half.text() == "图片没有传完整"

    served(tmp_path, go)


def test_only_open_pages_of_this_site_may_upload(tmp_path, monkeypatch):
    body = encoded(quarters())

    async def go(client):
        foreign = await client.post("/api/pictures", data=body, headers={"Origin": "https://example.com"})
        assert foreign.status == 403
        monkeypatch.setattr(picturefiles, "MAX_BYTES", 100)
        assert (await client.post("/api/pictures", data=body)).status == 413
        monkeypatch.setattr(picturefiles, "MAX_BYTES", 10_000_000)
        monkeypatch.setattr(netinfo, "is_local_request", lambda request: False)
        assert (await client.post("/api/pictures?client=ipad1", data=body)).status == 403
        async with client.ws_connect("/ws") as ws:
            await ws.send_json({"t": "hello", "v": 2, "client": "ipad1", "device": "ipad", "follow": True})
            await ws.receive_json()
            assert (await client.post("/api/pictures?client=ipad1", data=body)).status == 200

    served(tmp_path, go)


def test_a_full_disk_is_reported_and_leaves_nothing_behind(tmp_path, monkeypatch):
    def full(*args):
        raise OSError(28, "No space left on device")

    async def go(client):
        monkeypatch.setattr(picturefiles, "atomic_write", full)
        response = await client.post("/api/pictures", data=encoded(quarters()))
        assert response.status == 507
        assert not list((tmp_path / "data" / "docs").iterdir())

    served(tmp_path, go)


def test_the_name_of_a_picture_is_told_only_to_devices_looking_at_the_picture(tmp_path, monkeypatch):
    """名字就是取图的钥匙：看着别的白板的设备不能知道。"""
    body = encoded(quarters())
    src = picturefiles.name_of(body)
    monkeypatch.setattr(netinfo, "is_local_request", lambda request: request.query.get("mac") == "1")

    async def told(ws):
        """这条连接到现在为止收到的 picture 消息。"""
        await ws.send_json({"t": "ping", "at": 1})
        names = []
        while (message := await ws.receive_json(timeout=5))["t"] != "pong":
            if message["t"] == "picture":
                names.append(message["src"])
        return names

    async def go(client):
        hub = client.server.app[HUB_KEY]
        first = hub.current_id

        async def opened(ws, name, board):
            hello = {"t": "hello", "v": 2, "client": name, "device": "ipad", "follow": False, "board": board}
            await ws.send_json(hello)
            assert await told(ws) == []

        async with client.ws_connect("/ws") as away, client.ws_connect("/ws?mac=1") as here:
            await opened(away, "ipad1", first)
            other = (await hub.create_board("board", ""))["id"]
            await opened(here, "mac1", other)
            assert {conn.id: conn.board for conn in hub.core.connections()} == {"ipad1": first, "mac1": other}
            assert (await client.post("/api/pictures?mac=1", data=body)).status == 200
            assert await told(away) == [] and await told(here) == [], "还没有放到哪块白板上"
            runtime = hub.core.runtime(other)
            assert runtime.apply({"op": "add", "strokes": [picture(src)]})[1] is None
            assert (await client.post("/api/pictures?mac=1", data=body)).status == 200
            assert await told(here) == [src]
            assert await told(away) == []

    served(tmp_path, go)


@pytest.mark.parametrize("why, status", [("cancelled", 503), ("start", 503), ("timeout", 503), ("crash", 422)])
def test_only_a_picture_that_is_really_unusable_is_refused_for_good(tmp_path, monkeypatch, why, status):
    """422 以后页面就删掉自己那一份。应用正要退出、忙不过来时没看成，不是图片的错：等会儿再传。"""

    def gone(*args, **kwargs):
        raise docproc.WorkerGone(why, op="picture_check")

    monkeypatch.setattr(picturefiles.docproc, "call", gone)

    async def go(client):
        assert (await client.post("/api/pictures", data=encoded(quarters()))).status == status

    served(tmp_path, go)


def test_uploads_wait_their_turn_before_their_content_is_read(tmp_path, monkeypatch):
    """三台设备各来两张：没轮到的不读进内存；一台设备传到一半不动，只占住它自己的一个名额。"""
    arrived, reading, seen = [], [], []
    read = picture_routes.read_body

    async def go(client):
        everyone_is_here = asyncio.Event()

        def who(request):
            arrived.append(request.query["client"])
            if len(arrived) == 6:
                everyone_is_here.set()
            return SimpleNamespace(id=request.query["client"])

        async def counted(request, *args):
            reading.append(request.query["client"])
            seen.append(tuple(reading))
            try:
                return await read(request, *args)
            finally:
                reading.remove(request.query["client"])

        async def halting():
            yield b"\x89PNG\r\n\x1a\n"
            await everyone_is_here.wait()
            yield bytes(100_000)

        monkeypatch.setattr(picture_routes, "require_connected", who)
        monkeypatch.setattr(picture_routes, "read_body", counted)
        sent = (client.post(f"/api/pictures?client=c{n % 3}", data=halting()) for n in range(6))
        assert {answer.status for answer in await asyncio.gather(*sent)} == {422}
        assert len(seen) == 6
        for now in seen:
            assert len(now) <= picture_routes.RECEIVING and len(set(now)) == len(now), now

    served(tmp_path, go)


def test_an_upload_that_stops_half_way_gives_up_its_place(tmp_path, monkeypatch):
    monkeypatch.setattr(picture_routes, "STALLED_SECONDS", 0.2)

    async def go(client):
        answered = asyncio.Event()

        async def stuck():
            yield b"\x89PNG\r\n\x1a\n"
            await answered.wait()

        waiting = asyncio.ensure_future(client.post("/api/pictures", data=stuck()))
        assert (await client.post("/api/pictures", data=encoded(quarters()))).status == 200
        assert (await waiting).status == 408
        answered.set()

    served(tmp_path, go)


def test_a_nearly_full_disk_takes_no_more_pictures(tmp_path, monkeypatch):
    """剩下的地方留给白板存盘。"""
    usage = SimpleNamespace(free=picturefiles.MIN_FREE + 100)
    monkeypatch.setattr(picturefiles.shutil, "disk_usage", lambda path: usage)

    async def go(client):
        assert (await client.post("/api/pictures", data=encoded(quarters()))).status == 507
        usage.free = picturefiles.MIN_FREE * 2
        assert (await client.post("/api/pictures", data=encoded(quarters()))).status == 200

    served(tmp_path, go)
