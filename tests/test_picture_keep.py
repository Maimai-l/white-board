"""图片文件跟着白板走、什么时候清：复制、备份、恢复、导出和导入 .wbz、回收站、彻底删除、应用的空间。"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import urllib.request
import zlib

import pytest
from picture_help import encoded, picture, quarters
from test_backup import get, make_config, running, upgrade

from whiteboard import docproc, models, picturekeep, picturefiles
from whiteboard.hub import Hub
from whiteboard.store import BoardStore

DAY = 86400.0
START = 1_800_000_000.0
BODY = encoded(quarters())
SRC = picturefiles.name_of(BODY)


class Library:
    """一份存储目录和它的 Hub，不起服务端；``pictures`` 是现在存着的图片。"""

    def __init__(self, root):
        self.root = root
        self.hub = Hub(BoardStore(root))
        self.store = self.hub.store
        self.board_id = self.hub.current_id

    def __getattr__(self, name):
        method = getattr(self.hub, name)
        return lambda *args, **kwargs: asyncio.run(method(*args, **kwargs))

    def paste(self, body=BODY, board_id=None, **options):
        src = self.store.pictures.add(body)["src"]
        self.store.pictures._wanted.clear()  # 当成是很久以前收下的
        op, reason = self.hub.board(board_id or self.board_id).apply(
            {"op": "add", "strokes": [picture(src, **options)]}
        )
        assert reason is None
        return src

    @property
    def pictures(self):
        return set(self.store.pictures.names())

    def wait(self, days, since=START):
        """过 ``days`` 天，每天看一次；返回清掉了哪些。"""
        gone = []
        for step in range(int(days) + 1):
            gone += self.sweep_pictures(since + step * DAY)
        return gone


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path / "data")


def reopened(library):
    """退出再打开：内存里记着的（能撤销的那些）都没有了。"""
    library.hub.save_all()
    library.store.core.close()
    return Library(library.root)


# ---------------------------------------------------------------- 清理


def test_a_picture_nobody_uses_any_more_goes_after_thirty_days(library):
    library.paste()
    library.trash_board(library.board_id)
    library.purge_board(library.board_id)
    again = reopened(library)
    assert again.wait(29) == [] and again.pictures == {SRC}
    assert again.wait(2, START + 29 * DAY) == [SRC] and not again.pictures


def test_a_picture_stays_while_any_board_shows_it(library):
    library.paste()
    copy = library.duplicate_board(library.board_id)
    library.trash_board(library.board_id)
    library.purge_board(library.board_id)
    again = reopened(library)
    assert again.wait(90) == [] and again.pictures == {SRC}
    again.trash_board(copy["id"])
    again = reopened(again)
    assert again.wait(90, START + 90 * DAY) == [], "回收站里的也算用着"


def test_a_picture_used_only_in_a_board_that_is_not_saved_yet_stays(library):
    library.hub.save_all()
    library.paste()
    assert library.wait(90) == [] and library.pictures == {SRC}


def test_a_deleted_picture_can_be_brought_back_as_long_as_the_board_is_open(library):
    library.paste()
    library.hub.board().apply({"op": "remove", "ids": ["pic"]})
    library.hub.save_all()
    assert library.wait(90) == []


def test_using_a_picture_again_starts_the_wait_over(library):
    library.paste()
    library.hub.board().apply({"op": "remove", "ids": ["pic"]})
    again = reopened(library)
    assert again.wait(29) == []
    again.paste(picture_id="again")
    assert again.wait(1, START + 29.5 * DAY) == []
    again.hub.board().apply({"op": "remove", "ids": ["again"]})
    again = reopened(again)
    assert again.wait(29, START + 31 * DAY) == [] and again.pictures == {SRC}


def test_a_clock_that_jumps_ahead_deletes_nothing(library):
    library.paste()
    library.hub.board().apply({"op": "clear"})
    again = reopened(library)
    again.sweep_pictures(START)
    for _ in range(5):
        assert again.sweep_pictures(START + 4000 * DAY) == []
    assert again.pictures == {SRC}


def test_a_picture_that_was_just_uploaded_stays_even_when_an_old_copy_was_due(library):
    library.store.pictures.add(BODY)
    assert library.wait(90) == [], "放它的操作还在路上"


def test_a_picture_in_the_board_of_an_app_or_in_a_backup_of_a_locked_board_stays(library):
    for folder in ("spaces/demo/boards", "backups/locked"):
        library.store.pictures.add(BODY)
        library.store.pictures._wanted.clear()
        path = library.root / folder / "b.wbz"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(zlib.compress(json.dumps({"v": 9, "future": {"held": SRC}}).encode()))
        assert library.wait(40) == [], folder
        path.unlink()
    assert library.wait(40) == [SRC]


@pytest.mark.parametrize("how", ["damaged", "missing", "in the cloud", "app"])
def test_nothing_is_deleted_while_a_board_cannot_be_read(library, how):
    library.paste()
    library.hub.board().apply({"op": "clear"})
    other = library.create_board("board", "")["id"]
    again = reopened(library)
    path = again.store.core.board_path(other)
    assert path.exists()
    if how == "damaged":
        path.write_bytes(b"not a board")
    elif how == "missing":
        path.unlink()
    elif how == "in the cloud":
        path.with_name(f".{path.name}.icloud").write_bytes(b"")
    else:
        broken = again.root / "spaces" / "demo" / "boards" / "x.wbz"
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b"not a board")
    assert again.wait(90) == [] and again.pictures == {SRC}


def test_a_damaged_list_of_unused_pictures_starts_over(library, caplog):
    library.paste()
    library.hub.board().apply({"op": "clear"})
    again = reopened(library)
    again.wait(29)
    (again.root / picturekeep.LEDGER).write_text("{")
    assert again.wait(29, START + 30 * DAY) == [] and "重新算起" in caplog.text


def test_originals_of_documents_are_never_swept(library):
    prepared = library.store.prepare_doc(encoded(quarters(), "JPEG"), "a.jpg")
    meta = library.add_doc(prepared)
    again = reopened(library)
    again.wait(90)
    assert again.store.doc_path(meta["id"]) is not None


# ---------------------------------------------------------------- 跟着白板走


def exported(library, board_id=None):
    library.hub.save_all()
    path = library.store.core.board_path(board_id or library.board_id)
    return library.store.pictures.pack(path.read_bytes())


def test_a_board_file_sent_to_another_computer_brings_its_pictures(library, tmp_path):
    library.paste()
    library.paste(at=(300, 300), picture_id="twice")
    sent = tmp_path / "sent.wbz"
    sent.write_bytes(exported(library))
    other = Library(tmp_path / "other")
    meta = other.import_board_file(sent)
    assert other.pictures == {SRC} and other.store.pictures.path(SRC).read_bytes() == BODY
    strokes = other.store.load_board(meta["id"])[1]
    assert [s["src"] for s in strokes] == [SRC, SRC]
    kept = json.loads(zlib.decompress(other.store.core.board_path(meta["id"]).read_bytes()))
    assert "pictures" not in kept, "存下来的白板文件里不再带着图片"


def test_a_board_without_pictures_is_exported_byte_for_byte(library):
    library.hub.save_all()
    path = library.store.core.board_path(library.board_id)
    assert exported(library) == path.read_bytes()


def test_a_board_file_put_into_the_folder_by_hand_or_by_an_older_version_gives_up_its_pictures(library, tmp_path):
    """1.3.3 导入时把带着图片的文件原样放进 boards/，不认识里面的图片。升级以后打开、写字、存盘，图片要还在。"""
    library.paste()
    body = exported(library)
    root = tmp_path / "older"
    Library(root).hub.save_all()
    (root / "boards" / "sent.wbz").write_bytes(body)
    newer = Library(root)
    runtime = newer.hub.board("sent")
    assert newer.pictures == {SRC}
    runtime.apply({"op": "add", "strokes": [{"id": "ink", "p": [0, 0, 1, 5, 5, 1]}]})
    newer.hub.save_all()
    assert newer.store.pictures.path(SRC).read_bytes() == BODY


def test_a_board_whose_pictures_cannot_be_stored_is_not_written_over(library, tmp_path, monkeypatch):
    library.paste()
    body = exported(library)
    root = tmp_path / "full"
    Library(root).hub.save_all()
    held = root / "boards" / "sent.wbz"
    held.write_bytes(body)

    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(picturefiles, "atomic_write", full)
    newer = Library(root)
    runtime = newer.hub.board("sent")
    assert runtime.locked
    runtime.apply({"op": "clear"})
    monkeypatch.undo()
    newer.hub.save_all()
    assert held.read_bytes() == body


def test_a_damaged_picture_in_a_board_file_does_not_stop_the_import(library, tmp_path, caplog):
    library.paste()
    payload = json.loads(zlib.decompress(exported(library)))
    good = encoded(quarters(100, 100))
    payload["pictures"] = {
        SRC: payload["pictures"][SRC][:40],
        "../../escape": payload["pictures"][SRC],
        picturefiles.name_of(good): "****",
        picturefiles.name_of(b"%PDF-1.4"): "JVBERi0xLjQ=",
    }
    sent = tmp_path / "sent.wbz"
    sent.write_bytes(zlib.compress(json.dumps(payload).encode()))
    other = Library(tmp_path / "other")
    assert other.import_board_file(sent) and not other.pictures
    assert not list(tmp_path.rglob("*escape*")) and "不完整或者不是图片" in caplog.text


def test_a_board_imported_from_a_backup_finds_its_pictures_there(tmp_path):
    config = make_config(tmp_path, port=8493)
    with running(config) as server:
        request = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/pictures", data=BODY, method="POST")
        with urllib.request.urlopen(request, timeout=20) as response:
            assert json.loads(response.read())["src"] == SRC
        board_id = server.hub.current_id
        server.hub.board().apply({"op": "add", "strokes": [picture(SRC)]})
    made = upgrade(config)
    assert (made / "docs" / f"picture-{SRC}.png").read_bytes() == BODY

    other = Library(tmp_path / "other")
    other.import_board_file(made / "boards" / f"{board_id}.wbz")
    assert other.pictures == {SRC}

    # 照 docs/format.zh-CN.md 的步骤整份恢复：原来的目录没有了也不影响
    restored = make_config(tmp_path, "restored", port=8493)
    shutil.copytree(made, restored.data_dir)
    shutil.rmtree(config.data_dir)
    with running(restored) as server:
        assert len(get(server, f"/api/pictures/{SRC}?w=200")) > 100
        assert [s["src"] for s in server.hub.store.load_board(board_id)[1]] == [SRC]


def test_downloading_a_board_file_and_a_copy_both_carry_the_pictures(tmp_path):
    config = make_config(tmp_path, port=8493)
    with running(config) as server:
        server.hub.store.pictures.add(BODY)
        server.hub.board().apply({"op": "add", "strokes": [picture(SRC)]})
        body = get(server, f"/api/export/{server.hub.current_id}?format=wbz")
        made = get(server, f"/api/export/{server.hub.current_id}?format=pdf")
    assert set(json.loads(zlib.decompress(body))["pictures"]) == {SRC}
    assert b"/Subtype /Image" in made


def test_a_missing_picture_does_not_stop_the_board_file_from_being_exported(library, caplog):
    library.paste()
    library.store.pictures.path(SRC).unlink()
    assert "pictures" not in json.loads(zlib.decompress(exported(library)))
    assert "文件不在" in caplog.text


def test_reading_boards_for_the_sweep_does_not_hold_the_app_up(library):
    """只有用着图片的时候才看白板文件，看过的没变就不再读。"""
    seen = []
    library.paste()
    library.hub.save_all()
    real = picturekeep.names_in

    def counted(raw):
        seen.append(len(raw))
        return real(raw)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(picturekeep, "names_in", counted)
        library.wait(2)
        assert len(seen) == 1
