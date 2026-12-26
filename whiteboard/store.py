"""白板应用的存储：inksync 的 :class:`FileStorage` 加上白板应用自己的数据。

* ``thumbs/<board_id>.png``：Mac 端选择白板用的缩略图；
* ``docs/<board_id>.<扩展名>``：文档板的原件（PDF / 图片），原样保存、只读不改；
* ``docs/picture-<名字>.<扩展名>``：贴在白板上的图片（``picturefiles``）；
* 文件夹名单、排序和当前白板：存在 ``space.json``（``FileStorage.kv``）；
* 至少有一块还在用的白板：白板应用总要显示一块，当前白板不能在回收站里
  （``meta.data.trashed``），一块还在用的都没有时新建一块空白板。

这里的方法都在事件循环线程（或测试的主线程）中同步调用，只处理没有载入内存的
白板；已经载入的白板必须经过 :class:`whiteboard.hub.Hub`，否则自动保存会拿内存里
的内容覆盖回去。首次以 1.1 打开 1.0.x 存储目录时的迁移也在这里（见 ``_migrate``）。
"""

from __future__ import annotations

import logging
import os
import shutil
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from inksync import tempfiles
from inksync.storage import (  # noqa: F401 - 白板应用和测试沿用这些名字
    BOARD_SUFFIX,
    BoardFileError,
    FileStorage,
    _atomic_write,
    atomic_write,
    newest_version,
)

from . import contentkinds, models  # noqa: F401 - 打开白板之前要把各种内容都登记好
from .picturefiles import PictureFiles, from_heic, kind_of

log = logging.getLogger(__name__)

# 白板应用能读的最高版本：inksync 自己的（3），加上这里另外登记的内容（图片是 4）
FILE_VERSION = newest_version()


def _safe(board_id: str) -> str:
    return "".join(ch for ch in board_id if ch.isalnum() or ch in "-_")


def _original(data: bytes, filename: str) -> Tuple[bytes, str]:
    """导入的文件存成什么、扩展名是什么。iPhone 的 HEIC 转换成 JPEG，扩展名写成 .jpg 的也认得出来。"""
    from . import docs

    suffix = Path(filename or "").suffix.lower()
    if suffix not in docs.IMPORT_SUFFIXES:
        raise docs.DocError(f"不支持的文件类型：{suffix or '无扩展名'}")
    if not data:
        raise docs.DocError("文件是空的")
    if suffix in docs.HEIC_SUFFIXES or (suffix in docs.IMAGE_SUFFIXES and kind_of(data) == "HEIC"):
        return from_heic(data), ".jpg"
    return data, suffix


def _place_original(original: Path, target: Path) -> None:
    """让 ``target`` 也是这份原件。原件从不就地改写，同一个磁盘上用硬链接就行，不占地方；
    建不了硬链接的磁盘（exFAT、有的网络盘）才复制。"""
    try:
        os.link(original, target)
        return
    except OSError as exc:
        log.info("store._place_original：%s 建不了硬链接，改用复制：%s", target.name, exc)
    with tempfiles.beside(target) as partial:
        shutil.copyfile(original, partial)
        os.replace(partial, target)


class BoardStore:
    """白板应用的用户空间。"""

    def __init__(self, data_dir: os.PathLike | str):
        root = Path(data_dir).expanduser()
        self.data_dir = root
        self.thumbs_dir = root / "thumbs"
        # 文档板的原件（PDF / 图片）原样放着，只读不改。
        self.docs_dir = root / "docs"
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        self.pictures = PictureFiles(self.docs_dir)
        self.core = FileStorage(
            root,
            convert_meta=models.convert_v1_meta,
            convert_copy=self._own_original,
            unpack=self.pictures.unpack,
        )
        for folder in (self.thumbs_dir, self.docs_dir):
            tempfiles.clear(folder)
        self.boards_dir = self.core.boards_dir
        self.kv = self.core.kv
        self._migrate()
        self._sync_folders()
        self.ensure_current()

    # ------------------------------------------------------------ 迁移

    def _migrate(self) -> None:
        """首次以 1.1 打开 1.0.x 存储目录（docs/design/inksync-redesign.zh-CN.md 4.6 节）。

        备份由 ``backup.backup_if_upgraded`` 在这之前完成。"""
        legacy = self.core.legacy_index
        if legacy is None:
            return
        if not self.kv.readable:
            log.warning("store._migrate：space.json 现在读不出来，1.0.x 的索引下次启动再迁移")
            return
        boards = legacy.get("boards") if isinstance(legacy.get("boards"), list) else []
        order = [m.get("id") for m in boards if isinstance(m, dict) and isinstance(m.get("id"), str)]
        folders = [models.sanitize_folder(f) for f in legacy.get("folders") or []]
        folders = [f for i, f in enumerate(folders) if f and f not in folders[:i]]
        current = legacy.get("current") if isinstance(legacy.get("current"), str) else None
        self.kv.set("order", [board_id for board_id in order if self.core.exists(board_id)])
        self.kv.set("folders", folders)
        if current:
            self.kv.set("current", current)
        self._move_app_boards()
        old = self.data_dir / "index.json"
        try:
            old.replace(self.data_dir / "index.v1.json")
        except OSError as exc:
            log.warning("index.json 改名失败：%s", exc)
        log.info("已迁移 1.0.x 的索引：%d 块白板，%d 个文件夹", len(order), len(folders))

    def _move_app_boards(self) -> None:
        """1.0.1 中带 app 的白板移进对应应用的空间。"""
        for meta in self.core.list(limit=None):
            app = meta.get("data", {}).get("app")
            if not isinstance(app, str) or not models.APP_RE.match(app):
                continue
            target = self.data_dir / "spaces" / app / "boards"
            target.mkdir(parents=True, exist_ok=True)
            source = self.core.board_path(meta["id"])
            try:
                shutil.move(str(source), str(target / source.name))
            except OSError as exc:
                log.error("应用白板 %s 移动失败：%s", meta["id"], exc)
                continue
            self.core.drop(meta["id"])
            self.thumb_path(meta["id"]).unlink(missing_ok=True)
            log.info("应用白板 %s 移入空间 %s", meta["id"], app)

    # ------------------------------------------------------------ 查询

    def get_meta(self, board_id: str) -> Optional[Dict[str, Any]]:
        return self.core.get_meta(board_id)

    def order(self) -> List[str]:
        order = self.kv.get("order") or []
        return [board_id for board_id in order if isinstance(board_id, str)]

    def list_metas(self) -> List[Dict[str, Any]]:
        """全部白板，按界面上的顺序：拖动排过的按排好的顺序，其余的新建的在前。

        回收站里的先核对一遍文件：可能已经在另一台电脑上恢复了，不能照旧的登记清理掉。"""
        metas = self.core.list(limit=None, order=self.order())
        if any([self.core.refresh(m["id"]) for m in metas if models.trashed_at(m) is not None]):
            metas = self.core.list(limit=None, order=self.order())
        return metas

    def folders(self) -> List[str]:
        return list(self.kv.get("folders") or [])

    @property
    def current_id(self) -> Optional[str]:
        current = self.kv.get("current")
        return current if isinstance(current, str) else None

    def first_live_id(self) -> Optional[str]:
        """按界面上的顺序，第一块不在回收站里的白板；全都在回收站里时返回 None。"""
        for meta in self.list_metas():
            if models.trashed_at(meta) is None:
                return meta["id"]
        return None

    def ensure_current(self) -> bool:
        """当前白板不存在或者在回收站里时，换成第一块还在用的；一块都没有就新建一块。
        换了返回 True。"""
        current = self.current_id
        meta = self.core.get_meta(current) if current else None
        if meta is not None and models.trashed_at(meta) is None:
            return False
        live = self.first_live_id()
        if live is None:
            live = self.create_board(make_current=False)["id"]
        self.kv.set("current", live, guess=True)
        return True

    def set_current(self, board_id: str) -> None:
        if self.core.exists(board_id) and board_id != self.current_id:
            self.kv.set("current", board_id)

    # ------------------------------------------------------------ 文件夹与排序

    def _sync_folders(self) -> None:
        """白板上写着的文件夹名一定要在名单里，否则那块白板会从界面上消失。

        回收站里的白板不算：它记着的是删掉之前所在的文件夹，那个文件夹可能已经删了，
        恢复的时候才重新建（``Hub.restore_board``）。"""
        known = self.folders()
        added = False
        for meta in self.core.list(limit=None):
            if models.trashed_at(meta) is not None:
                continue
            name = models.folder_of(meta)
            if name and name not in known:
                known.append(name)
                added = True
        if added:
            self.kv.set("folders", known, guess=True)

    def create_folder(self, name: str) -> str:
        """新建一个空文件夹，返回规整之后的名字；名字为空或者已经有了就返回空串。"""
        clean = models.sanitize_folder(name)
        folders = self.folders()
        if not clean or clean in folders:
            return ""
        self.kv.set("folders", folders + [clean])
        return clean

    def forget_folder(self, name: str) -> bool:
        folders = self.folders()
        if name not in folders:
            return False
        self.kv.set("folders", [f for f in folders if f != name])
        return True

    def rename_folder_entry(self, name: str, to: str, keep: bool = False) -> None:
        """名单里的 ``name`` 换成 ``to``。``keep``：还有白板没能改过去（文件不在），原来的也留着，排在后面。"""
        self.kv.set(
            "folders", [new for f in self.folders() for new in (([to, f] if keep else [to]) if f == name else [f])]
        )

    def set_order(self, ids: Any) -> bool:
        """按 ``ids`` 给白板重新排序。

        列表里的白板只占用它们原来占着的那几个位置，别的白板一个都不动——界面上
        送来的是当前这一层看到的顺序（最外面那层，或者某个文件夹里那几块），
        不是全部白板。
        """
        if not isinstance(ids, list):
            return False
        current = [m["id"] for m in self.list_metas()]
        known = set(current)
        wanted: List[str] = []
        for board_id in ids:
            if isinstance(board_id, str) and board_id in known and board_id not in wanted:
                wanted.append(board_id)
        if len(wanted) < 2:
            return False
        picked = set(wanted)
        slots = [i for i, board_id in enumerate(current) if board_id in picked]
        if [current[i] for i in slots] == wanted:
            return False  # 顺序没变，不用写盘也不用广播
        for slot, board_id in zip(slots, wanted):
            current[slot] = board_id
        self.kv.set("order", current)
        return True

    # ------------------------------------------------------------ 没有载入内存的白板

    def create_board(
        self,
        name: str = "",
        make_current: bool = True,
        kind: str = "board",
        board_id: Optional[str] = None,
        **fields: Any,
    ) -> Dict[str, Any]:
        """直接在磁盘上建一块白板（不经过 Hub）。``fields`` 可以给出 canvas、layers、data 等。"""
        spec = dict(models.spec_for_kind(kind), name=name, **fields)
        meta = models.new_board_meta(board_id, spec)
        mtime = self.core.write_file(meta, [])
        self.core.put_meta(meta, mtime)
        self.put_front(meta["id"])
        if make_current:
            self.kv.set("current", meta["id"])
        return meta

    def put_front(self, board_id: str) -> None:
        """新建或导入的白板排在最前面。"""
        order = [b for b in self.order() if b != board_id]
        self.kv.set("order", [board_id] + order)

    def put_after(self, board_id: str, after: str) -> None:
        """把 ``board_id`` 排在 ``after`` 后面（复制出来的白板紧挨着原来那块）。
        ``after`` 不存在时排在最前面。"""
        order = [m["id"] for m in self.list_metas() if m["id"] != board_id]
        position = order.index(after) + 1 if after in order else 0
        order.insert(position, board_id)
        self.kv.set("order", order)

    def edit_meta(self, board_id: str, **changes: Any) -> bool:
        """改一块没有载入内存的白板的元数据：同时改索引和白板文件。文件不在、写不进去时返回 False。

        ``changes`` 可以是 name、background、layers、data（data 按键合并）。"""
        current = self.core.get_meta(board_id)
        if current is None:
            return False
        merged = models.apply_meta_patch(current, changes)
        if merged is None or merged == current:
            return False
        try:
            mtime = self.core.rewrite_meta(merged)
        except (OSError, ValueError, zlib.error) as exc:
            log.error("白板 %s 改元数据时写文件失败：%s", board_id, exc)
            return False
        if mtime is None:
            return False  # 文件不在，没有改成；rewrite_meta 里记过日志
        self.core.put_meta(merged, mtime)
        return True

    def rename_board(self, board_id: str, name: str) -> bool:
        return self.edit_meta(board_id, name=name if isinstance(name, str) else "")

    def move_board(self, board_id: str, folder: str) -> bool:
        clean = models.sanitize_folder(folder)
        if not self.edit_meta(board_id, data={"folder": clean or None}):
            return False
        if clean:
            self.create_folder(clean)
        return True

    def rename_folder(self, name: str, to: str) -> bool:
        """给文件夹改名（白板都没有载入内存时用；否则走 Hub）。"""
        clean = models.sanitize_folder(name)
        target = models.sanitize_folder(to)
        folders = self.folders()
        if not target or target == clean or clean not in folders or target in folders:
            return False
        moved, left = 0, 0
        for meta in self.list_metas():
            if models.folder_of(meta) == clean:
                done = self.edit_meta(meta["id"], data={"folder": target})
                moved, left = moved + done, left + (not done and models.trashed_at(meta) is None)
        return self.finish_folder_rename(clean, target, moved, left)

    def finish_folder_rename(self, name: str, to: str, moved: int, left: int) -> bool:
        """里面的白板改完之后改名单。有 ``left`` 块没改成（文件不在）的留在原来的文件夹；一块都没改成就不改。"""
        if left:
            log.warning("BoardStore：文件夹改名时 %d 块白板没有改成，留在原来的文件夹里", left)
        if left and not moved:
            return False
        self.rename_folder_entry(name, to, keep=bool(left))
        return True

    def delete_folder(self, name: str) -> bool:
        """删文件夹不删白板（白板都没有载入内存时用；否则走 Hub）。回收站里的白板
        留着原来的文件夹名，恢复时放回去。"""
        clean = models.sanitize_folder(name)
        if clean not in self.folders():
            return False
        moved, left = 0, 0
        for meta in self.list_metas():
            if models.folder_of(meta) == clean and models.trashed_at(meta) is None:
                done = self.edit_meta(meta["id"], data={"folder": None})
                moved, left = moved + done, left + (not done)
        return self.finish_folder_delete(clean, moved, left)

    def finish_folder_delete(self, name: str, moved: int, left: int) -> bool:
        """里面的白板移出来之后去掉名字。有 ``left`` 块没移成（文件不在）的，文件夹和它们都留着。"""
        if left:
            log.warning("BoardStore：删文件夹时 %d 块白板没有移出来，文件夹留着", left)
            return moved > 0
        return self.forget_folder(name)

    def delete_board(self, board_id: str) -> bool:
        """删一块没有载入内存的白板；否则走 Hub。"""
        if not self.core.drop(board_id):
            return False
        self.core.delete_file(board_id)
        self.delete_files(board_id)
        self.forget_board(board_id)
        return True

    def save_board(self, meta: Dict[str, Any], strokes: List[Dict[str, Any]]) -> None:
        meta = models.sanitize_meta(meta)
        self.core.put_meta(meta, self.core.write_file(meta, strokes))

    def open_board(self, board_id: str):
        meta, strokes, problem = self.core.read_file(board_id)
        if not self.core.board_path(board_id).exists():
            meta = self.core.get_meta(board_id) or meta
        return meta, strokes, problem

    def load_board(self, board_id: str):
        meta, strokes, _problem = self.open_board(board_id)
        return meta, strokes

    def delete_files(self, board_id: str) -> None:
        """删白板时顺带删掉缩略图和文档原件。"""
        self.thumb_path(board_id).unlink(missing_ok=True)
        doc = self.doc_path(board_id)
        if doc is not None:
            doc.unlink(missing_ok=True)

    def forget_board(self, board_id: str) -> None:
        """白板彻底删除之后：从排序中去掉；当前白板被删时换成第一块还在用的，
        没有还在用的白板了就新建一块。"""
        order = self.order()
        if board_id in order:
            self.kv.set("order", [b for b in order if b != board_id])
        self.ensure_current()

    def board_id_of(self, path: Path) -> Optional[str]:
        return self.core.owns(path)

    def backup_board_file(self, board_id: str) -> Optional[Path]:
        return self.core.backup_file(board_id)

    @property
    def index_path(self) -> Path:
        return self.data_dir / "index.sqlite"

    # ------------------------------------------------------------ 缩略图

    def thumb_path(self, board_id: str) -> Path:
        return self.thumbs_dir / f"{_safe(board_id)}.png"

    def save_thumb(self, board_id: str, png: bytes) -> None:
        if not png.startswith(b"\x89PNG"):
            raise ValueError("缩略图必须是 PNG")
        atomic_write(self.thumb_path(board_id), png)

    # ------------------------------------------------------------ 文档板

    def doc_path(self, board_id: str) -> Optional[Path]:
        """文档板的原件路径；不是文档板或文件丢了就返回 None。"""
        safe = _safe(board_id)
        if not safe:
            return None
        for path in sorted(self.docs_dir.glob(f"{safe}.*")):
            if path.is_file():
                return path
        return None

    def prepare_doc(self, data: bytes, filename: str) -> Dict[str, Any]:
        """导入文档的前半段：把原件写进 docs/ 并读出页面信息。

        只碰 docs/ 下面一个新文件，不碰索引和任何白板，所以可以放到工作线程里跑
        （读大 PDF 要好一会儿）。后半段由 Hub 在事件循环线程上建板。
        """
        from . import docs  # 局部导入：没装 pypdf / pypdfium2 时其余功能照常

        data, suffix = _original(data, filename)
        board_id = models.new_id()
        target = self.docs_dir / f"{board_id}{suffix}"
        atomic_write(target, data)
        docs.stand_upright(target)
        try:
            info = docs.probe(target)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        info["name"] = Path(filename).name  # 存的是改名后的副本，这里留原文件名
        return {"id": board_id, "info": info, "filename": filename}

    # 导入前先暂存：PDF 多于一页时，页面先弹出导入对话框让用户选页（docs/backlog/014-import-pages.md）。
    # 暂存的原件放在 docs/staging/ 里，建板时搬到 docs/ 下；没建板的在下次启动时清掉。

    @property
    def staging_dir(self) -> Path:
        return self.docs_dir / "staging"

    def stage_doc(self, data: bytes, filename: str, limit: int) -> Dict[str, Any]:
        """把原件写进 docs/staging/ 并读出最多 ``limit`` 页的尺寸，返回和 prepare_doc 一样的结构。"""
        from . import docs  # 局部导入：没装 pypdf / pypdfium2 时其余功能照常

        data, suffix = _original(data, filename)
        stage_id = models.new_id()
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        target = self.staging_dir / f"{stage_id}{suffix}"
        atomic_write(target, data)
        docs.stand_upright(target)
        try:
            info = docs.probe(target, limit=limit)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        info["name"] = Path(filename).name
        return {"id": stage_id, "info": info, "filename": filename}

    def staged_path(self, stage_id: str) -> Optional[Path]:
        safe = _safe(stage_id)
        if not safe or not self.staging_dir.is_dir():
            return None
        for path in sorted(self.staging_dir.glob(f"{safe}.*")):
            if path.is_file():
                return path
        return None

    def commit_staged(self, stage_id: str) -> None:
        """暂存的原件搬到 docs/ 下，成为同一个 id 的文档板的原件。"""
        path = self.staged_path(stage_id)
        if path is None:
            raise FileNotFoundError(stage_id)
        path.replace(self.docs_dir / path.name)

    def drop_staged(self, stage_id: str) -> None:
        path = self.staged_path(stage_id)
        if path is not None:
            path.unlink(missing_ok=True)

    def clear_staging(self) -> None:
        """启动时清掉上次没建成板的暂存原件。"""
        if self.staging_dir.is_dir():
            shutil.rmtree(self.staging_dir, ignore_errors=True)

    @staticmethod
    def doc_meta(prepared: Dict[str, Any], name: str = "") -> Dict[str, Any]:
        """为 :meth:`prepare_doc` 准备好的原件生成文档板的元数据。"""
        board_id = prepared["id"]
        doc = models.sanitize_doc(prepared["info"])
        meta = models.new_board_meta(
            board_id,
            {
                "name": name or Path(prepared["filename"]).stem,
                "canvas": models.doc_canvas(doc),
                "background": {"pattern": "blank"},
                "layers": models.doc_layers(board_id, doc),
                "data": {"doc": doc},
            },
        )
        return meta

    def import_doc(self, data: bytes, filename: str, name: str = "") -> Dict[str, Any]:
        """由一份 PDF / 图片新建文档板（不经过 Hub，测试和工具用）。"""
        meta = self.doc_meta(self.prepare_doc(data, filename), name)
        self.core.put_meta(meta, self.core.write_file(meta, []))
        self.put_front(meta["id"])
        return meta

    def copy_files(self, source_id: str, board_id: str) -> None:
        """复制白板时带上缩略图和文档原件。原件丢了只记日志：复制出来的和原来那块一样缺原件。"""
        thumb = self.thumb_path(source_id)
        if thumb.exists():
            shutil.copy2(thumb, self.thumb_path(board_id))
        if models.doc_of(self.get_meta(source_id) or {}) is None:
            return
        original = self.doc_path(source_id)
        if original is None:
            log.warning("store.copy_files：文档板 %s 的原件不见了，复制出来的 %s 也没有原件", source_id, board_id)
            return
        shutil.copy2(original, self.docs_dir / f"{_safe(board_id)}{original.suffix.lower()}")

    def _own_original(self, source_id: str, meta: Dict[str, Any], save: Callable[[Dict[str, Any]], None]) -> None:
        """白板在别处改过、那一份另存成新白板之后：文档板带上自己的一份原件，页面图片换成自己的地址。

        由存储在工作线程中调用（``FileStorage`` 的 ``convert_copy``），所以不碰索引。原件放不下，或者
        元数据写不进去时，不留下原件，另存的那份仍然取原来那块的图片。"""
        doc, original = models.doc_of(meta), self.doc_path(source_id)
        if doc is None:
            return
        if original is None:
            log.warning("store._own_original：文档板 %s 的原件不见了，另存的 %s 也没有原件", source_id, meta["id"])
            return
        target = self.docs_dir / f"{_safe(meta['id'])}{original.suffix.lower()}"
        _place_original(original, target)
        try:
            save({**meta, "layers": models.doc_layers(meta["id"], doc)})
        except BaseException:
            target.unlink(missing_ok=True)
            raise

    def copy_doc_original(self, path: Path, old_id: str, board_id: str, meta: Dict[str, Any]) -> None:
        """导入 ``.wbz`` 文档板时复制原件：在文件旁边的 ``docs/`` 或上一级的 ``docs/`` 里按原 id 查找。"""
        if models.doc_of(meta) is None:
            return
        from . import docs  # noqa: WPS433

        safe = _safe(old_id)
        for folder in (path.parent / "docs", path.parent.parent / "docs"):
            found = (
                [
                    item
                    for item in sorted(folder.glob(f"{safe}.*"))
                    if item.is_file() and item.suffix.lower() in docs.SUFFIXES
                ]
                if safe and folder.is_dir()
                else []
            )
            if found:
                shutil.copy2(found[0], self.docs_dir / f"{board_id}{found[0].suffix.lower()}")
                return
        raise BoardFileError("这是文档板，但找不到它的原件（应在同一存储目录的 docs/ 里）")
