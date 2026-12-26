"""导入照片：照记着的方向转正，颜色描述文件和别的拍摄信息留着；透明的地方还是透明（033 的 C5）。"""

from __future__ import annotations

import io

import pytest

from whiteboard import docs, models
from whiteboard.store import BoardStore

Image = pytest.importorskip("PIL.Image")
ImageCms = pytest.importorskip("PIL.ImageCms")
TURN = 0x0112
MAKER = 0x010F


def photo(fmt="JPEG", turn=6, **kept):
    """正着看左上角是红的、300 × 400；文件里按 ``turn`` 存。"""
    upright = Image.new("RGB", (300, 400), (30, 160, 60))
    upright.paste((220, 30, 30), (0, 0, 150, 200))
    back = {1: None, 3: "ROTATE_180", 6: "ROTATE_90", 8: "ROTATE_270"}[turn]
    stored = upright.transpose(getattr(Image.Transpose, back)) if back else upright
    exif = Image.Exif()
    exif[TURN], exif[MAKER] = turn, "Apple"
    out = io.BytesIO()
    stored.save(out, fmt, exif=exif, **kept)
    return out.getvalue()


def near(color, want):
    return all(abs(a - b) < 12 for a, b in zip(color, want))


@pytest.mark.parametrize("fmt, name", [("JPEG", "a.jpg"), ("PNG", "a.png"), ("WEBP", "a.webp")])
@pytest.mark.parametrize("turn", [3, 6, 8])
def test_photos_are_turned_upright_when_imported(tmp_path, fmt, name, turn):
    store = BoardStore(tmp_path)
    prepared = store.prepare_doc(photo(fmt, turn), name)
    assert prepared["info"]["pages"] == [[300.0, 400.0]]
    path = next(store.docs_dir.glob(f"{prepared['id']}.*"))
    page = Image.open(io.BytesIO(docs.render_page(path, 0, 300)[0])).convert("RGB")
    out = Image.open(docs.export_image(path, [], tmp_path / f"out{path.suffix}")).convert("RGB")
    for image in (page, out):
        assert image.size[0] < image.size[1]
        assert near(image.getpixel((20, 20)), (220, 30, 30)) and near(
            image.getpixel((280 * image.width // 300, 20)), (30, 160, 60)
        )
    with Image.open(path) as kept:
        assert kept.getexif().get(TURN, 1) == 1 and kept.getexif()[MAKER] == "Apple"


def test_the_staged_file_of_the_import_dialog_is_turned_too(tmp_path):
    store = BoardStore(tmp_path)
    assert store.stage_doc(photo(), "a.jpg", 5)["info"]["pages"] == [[300.0, 400.0]]


def test_an_upright_photo_is_stored_as_it_came(tmp_path):
    store, data = BoardStore(tmp_path), photo(turn=1)
    prepared = store.prepare_doc(data, "a.jpg")
    assert next(store.docs_dir.glob(f"{prepared['id']}.*")).read_bytes() == data


def test_the_color_profile_stays(tmp_path):
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    store = BoardStore(tmp_path)
    prepared = store.prepare_doc(photo(icc_profile=profile), "a.jpg")
    path = next(store.docs_dir.glob(f"{prepared['id']}.*"))
    page = io.BytesIO(docs.render_page(path, 0, 300)[0])
    for image in (path, page, docs.export_image(path, [], tmp_path / "out.jpg")):
        assert Image.open(image).info.get("icc_profile") == profile


def test_clear_parts_stay_clear(tmp_path):
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(tmp_path / "a.png")
    body, kind = docs.render_page(tmp_path / "a.png", 0, 300)
    assert kind == "image/png" and Image.open(io.BytesIO(body)).convert("RGBA").getpixel((5, 5))[3] == 0


def test_pages_made_from_pictures_have_a_version_in_their_address():
    """浏览器把页图存一年：以前取过的黑底图，地址变了才会重新取。"""
    layers = [{"src": "/api/doc/b1/0?w={w}", "x": 0}]
    meta = {"data": {"doc": {"type": "image"}}, "layers": layers}
    assert models._screen_meta(meta)["layers"][0]["src"] == f"/api/doc/b1/0?w={{w}}&v={models.IMAGE_RENDER}"
    assert layers[0]["src"] == "/api/doc/b1/0?w={w}"


@pytest.mark.parametrize("name", ["a.heic", "a.HEIF", "a.jpg"])
def test_heic_is_stored_as_jpeg_whatever_it_is_called(tmp_path, monkeypatch, name):
    monkeypatch.setattr("whiteboard.store.from_heic", lambda data: photo())
    store = BoardStore(tmp_path)
    heic = b"\0\0\0\x18ftypheic" + b"\0" * 40
    for done in (store.prepare_doc(heic, name), store.stage_doc(heic, name, 5)):
        assert (done["info"]["ext"], done["info"]["name"], done["info"]["pages"]) == (".jpg", name, [[300.0, 400.0]])
