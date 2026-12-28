//! 导入的文件：文档板的原件和贴上去的图片，存在 `docs/` 里，和 Mac 应用的存储目录一样。
//!
//! 内核不认识 PDF 和图片。有几页、多大、画成什么样由外面的人看（iPad 外壳的 OwnFiles.swift）：它先把收到的文件放进
//! `incoming/`，用 `POST own/…` 说清楚是什么，之后建板、复制、删除都由这里管。`own/` 开头的只给外面的人用，
//! 网页的请求不能转到这上面来。

use std::collections::HashSet;
use std::fs;
use std::io;
use std::path::PathBuf;

use serde_json::{json, Value};

use super::{reply, Host, Reply, Room};
use crate::kernel::{is_board_id, new_id};
use crate::meta::cents;
use crate::pages::{Layout, MAX_PAGES};
use crate::shelf::folder_name;

/// 导入对话框开着没管，这么久之后丢掉，毫秒
const STAGE_TTL: u64 = 3_600_000;

/// 等着在导入对话框里选页的一份原件。
pub(super) struct Staged {
    id: String,
    ext: String,
    at: u64,
    info: Value,
}

/// 图片的名字是内容的摘要（picturefiles.name_of）。
pub(crate) fn is_picture(src: &str) -> bool {
    src.len() == 40 && src.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn sizes(info: &Value) -> Option<Vec<(f64, f64)>> {
    let side = |raw: &Value| raw.as_f64().filter(|one| *one > 0.0 && *one < 1e6).map(cents);
    let size = |page: &Value| Some((side(page.get(0)?)?, side(page.get(1)?)?));
    info["pages"].as_array()?.iter().map(size).collect::<Option<Vec<_>>>().filter(|pages| !pages.is_empty())
}

/// 扩展名写在文件名后面，和 Mac 应用的 `docs/` 一样：`.pdf`、`.jpg`。
fn extension(info: &Value) -> Option<&str> {
    let ext = info["ext"].as_str()?;
    let good = |byte: u8| byte.is_ascii_digit() || byte.is_ascii_lowercase();
    ((2..=8).contains(&ext.len()) && ext.starts_with('.') && ext.bytes().skip(1).all(good)).then_some(ext)
}

fn refuse(status: u16, why: &str) -> Reply {
    eprintln!("Host::files：{why}");
    reply(status, json!({ "error": why }))
}

impl Host {
    fn incoming(&self, id: &str, ext: &str) -> PathBuf {
        self.root.join("incoming").join(format!("{id}{ext}"))
    }

    fn docs(&self, board: &str, ext: &str) -> PathBuf {
        self.root.join("docs").join(format!("{board}{ext}"))
    }

    /// 这块文档板的原件；不是文档板时是 None。
    pub(super) fn original(&self, board: &str) -> Option<PathBuf> {
        let meta = self.meta(board)?;
        Some(self.docs(board, extension(&meta["data"]["doc"])?))
    }

    /// 上次没导入完的都不要了。
    pub(super) fn make_folders(&self) -> io::Result<()> {
        let incoming = self.root.join("incoming");
        if incoming.exists() {
            fs::remove_dir_all(&incoming)?;
        }
        fs::create_dir_all(incoming)?;
        fs::create_dir_all(self.root.join("docs"))
    }

    /// `docs/` 里有哪些，不带扩展名。
    pub(super) fn kept(&self) -> HashSet<String> {
        let entries = fs::read_dir(self.root.join("docs")).into_iter().flatten().flatten();
        entries.filter_map(|entry| Some(entry.path().file_stem()?.to_str()?.to_owned())).collect()
    }

    pub(super) fn files(&self, method: &str, parts: &[&str], body: &[u8]) -> Option<Reply> {
        let ask = || serde_json::from_slice::<Value>(body).unwrap_or_default();
        Some(match (method, parts) {
            ("POST", ["own", "file"]) => self.work(|room| self.arrived(room, ask())),
            ("POST", ["own", "picture"]) => self.work(|room| self.pictured(room, &ask())),
            ("POST", ["api", "doc", "stage", id]) => self.work(|room| self.picked(room, id, &ask())),
            ("DELETE", ["api", "doc", "stage", id]) => self.work(|room| {
                self.drop_staged(room, |one| one.id == *id);
                reply(200, json!({"ok": true}))
            }),
            // 量不出来时网页照缩放定字号，不对齐横线
            ("GET", ["api", "doc", board, "text-sizes"]) if self.meta(board).is_some() => {
                reply(200, json!({"sizes": [], "rights": []}))
            }
            ("GET", ["api", "doc", board, _, "text"]) if self.meta(board).is_some() => {
                reply(200, json!({"lines": [], "rules": []}))
            }
            // 白板文件由这里给；分页和画法网页自己算（own-export.js），501 就是让它算
            ("GET", ["api", "export", board, "pages"]) if self.meta(board).is_some() => refuse(501, "由网页分页"),
            ("POST", ["api", "export", board]) if self.meta(board).is_some() => {
                if ask()["format"] != "wbz" {
                    return Some(refuse(501, "由网页导出"));
                }
                let body = self.kernel.export_with_pictures(board, |src| self.picture(src))?;
                Reply { status: 200, kind: "application/octet-stream", body }
            }
            _ => return None,
        })
    }

    fn picture(&self, src: &str) -> Option<Vec<u8>> {
        let name = format!("picture-{src}.");
        let found = fs::read_dir(self.root.join("docs")).into_iter().flatten().flatten();
        let found = found
            .map(|entry| entry.path())
            .find(|path| path.file_name().and_then(|one| one.to_str()).is_some_and(|one| one.starts_with(&name)));
        let Some(path) = found else {
            eprintln!("Host::picture：图片 {src} 的文件不在，导出的白板文件里没有它");
            return None;
        };
        fs::read(&path).map_err(|exc| eprintln!("Host::picture：读不了 {}：{exc}", path.display())).ok()
    }

    /// 文件是 `incoming/<id><ext>`：`{"id", "ext", "name", "type": "pdf" | "image", "pages": [[宽, 高]…], "total"}`。
    /// 有 `"open": true` 的直接建板，放进 `folder`；没有就等着选页。
    fn arrived(&self, room: &mut Room, info: Value) -> Reply {
        let id = info["id"].as_str().unwrap_or_default().to_owned();
        let ext = extension(&info).unwrap_or_default().to_owned();
        if !is_board_id(&id) || ext.is_empty() || !self.incoming(&id, &ext).is_file() {
            return refuse(400, "收到的文件不在");
        }
        let now = (self.now)();
        self.drop_staged(room, |one| now.saturating_sub(one.at) > STAGE_TTL);
        let known = ["pdf", "image"].iter().any(|kind| info["type"] == *kind);
        let Some(count) = sizes(&info).filter(|_| known).map(|sizes| sizes.len()) else {
            self.remove(self.incoming(&id, &ext));
            return refuse(400, "收到的文件没有能看的页");
        };
        let total = info["total"].as_u64().unwrap_or(count as u64);
        let staged = Staged { id, ext, at: now, info };
        if staged.info["open"] == true {
            let all: Vec<usize> = (0..count.min(MAX_PAGES)).collect();
            let folder = folder_name(staged.info.get("folder"));
            let made = self.make_doc(room, &staged, &all, false, &folder);
            if made.is_err() {
                self.remove(self.incoming(&staged.id, &staged.ext));
            }
            return made
                .map_or_else(|why| refuse(400, &why), |meta| reply(200, json!({"board": meta, "total": total})));
        }
        let told = json!({"stage": staged.id, "name": staged.info["name"], "type": staged.info["type"],
            "total": total, "pages": staged.info["pages"]});
        room.staged.push(staged);
        reply(200, told)
    }

    /// 选好页了：`{"pages": [原件的页码…], "blanks": 每页后面加一页空白, "folder"}`。
    fn picked(&self, room: &mut Room, id: &str, ask: &Value) -> Reply {
        let Some(at) = room.staged.iter().position(|one| one.id == id) else {
            return refuse(400, "暂存的文件已经过期");
        };
        let page = |raw: &Value| raw.as_u64().and_then(|page| usize::try_from(page).ok());
        let pages = ask["pages"].as_array().and_then(|pages| pages.iter().map(page).collect::<Option<Vec<_>>>());
        let Some(mut pages) = pages else { return refuse(400, "pages 必须是页码列表") };
        pages.sort_unstable();
        pages.dedup();
        let staged = room.staged.remove(at);
        match self.make_doc(room, &staged, &pages, ask["blanks"] == true, &folder_name(ask.get("folder"))) {
            Ok(meta) => reply(200, json!({ "board": meta })),
            Err(why) => {
                room.staged.push(staged); // 换几页还可以再试
                refuse(400, &why)
            }
        }
    }

    fn make_doc(
        &self,
        room: &mut Room,
        staged: &Staged,
        pages: &[usize],
        blanks: bool,
        folder: &str,
    ) -> Result<Value, String> {
        let all = sizes(&staged.info).ok_or("页面信息不合法")?;
        if pages.is_empty() || pages.iter().any(|page| *page >= all.len()) {
            return Err("选的页不对".into());
        }
        let with_blank = |&page: &usize| [Some(Some(page)), blanks.then_some(None)].into_iter().flatten();
        let from: Vec<Option<usize>> = pages.iter().flat_map(with_blank).collect();
        if from.len() > MAX_PAGES {
            return Err(format!("一块白板最多 {MAX_PAGES} 页"));
        }
        let each = if blanks { 2 } else { 1 };
        let shown: Vec<_> = pages.iter().flat_map(|page| std::iter::repeat_n(all[*page], each)).collect();
        let id = new_id();
        let layout = Layout::new(&shown, Vec::new());
        let layers = layout.spots.iter().zip(&from).map(|(spot, from)| {
            let mut layer =
                json!({"x": spot.x, "y": spot.y, "width": spot.size.0, "height": spot.size.1, "sheet": true});
            if let Some(from) = from {
                layer["src"] = format!("/api/doc/{id}/{from}?w={{w}}").into();
            }
            layer
        });
        let name = staged.info["name"].as_str().unwrap_or_default();
        let mut doc = json!({"type": staged.info["type"], "name": name.chars().take(128).collect::<String>(),
            "ext": staged.ext, "pages": shown});
        if from.iter().enumerate().any(|(index, from)| *from != Some(index)) {
            doc["src"] = json!(from);
        }
        let mut data = json!({ "doc": doc });
        if room.shelf.has_folder(folder) {
            data["folder"] = folder.into();
        }
        let width = shown.iter().map(|size| size.0).fold(0.0, f64::max);
        let height = layout.spots.last().map_or(0.0, |spot| spot.y + spot.size.1);
        let stem = name.rsplit_once('.').map_or(name, |(stem, _)| if stem.is_empty() { name } else { stem });
        let spec = json!({"name": stem, "canvas": {"mode": "fixed", "width": width, "height": cents(height)},
            "background": {"pattern": "blank"}, "layers": layers.collect::<Vec<_>>(), "data": data});
        // 先把原件写到磁盘上、放好，再有白板：中间断电只会多一个没人用的文件
        let (from, to) = (self.incoming(&staged.id, &staged.ext), self.docs(&id, &staged.ext));
        fs::File::open(&from)
            .and_then(|file| file.sync_all())
            .and_then(|()| fs::rename(&from, &to))
            .map_err(|exc| format!("原件存不下：{exc}"))?;
        let made = self.kernel.open_board(&id, Some(&spec)).and_then(|_| self.meta(&id).ok_or("白板没有建成".into()));
        if made.is_err() {
            if let Err(exc) = fs::rename(&to, &from) {
                eprintln!("Host::make_doc：{id} 没有建成，原件也放不回去：{exc}");
            }
        } else {
            room.shelf.put_front(&id);
            room.shelf.select(&id);
            self.switch(room);
        }
        made
    }

    fn drop_staged(&self, room: &mut Room, gone: impl Fn(&Staged) -> bool) {
        for one in room.staged.extract_if(.., |one| gone(one)) {
            self.remove(self.incoming(&one.id, &one.ext));
        }
    }

    /// 图片存好了（`docs/picture-<名字>.<扩展名>`）：正看着它的网页还画着灰框，马上换上。
    fn pictured(&self, room: &mut Room, ask: &Value) -> Reply {
        let src = ask["src"].as_str().unwrap_or_default();
        if !is_picture(src) {
            return refuse(400, "不是图片的名字");
        }
        let told = json!({"t": "picture", "src": src});
        let shown = format!("\"{src}\"");
        let boards: Vec<(u64, String)> = room.conns.iter().map(|(conn, one)| (*conn, one.board.clone())).collect();
        for (conn, board) in boards {
            if self.kernel.snapshot(&board).is_some_and(|whole| whole.contains(&shown)) {
                self.say(room, conn, &told);
            }
        }
        reply(200, json!({"ok": true}))
    }

    /// 复制文档板：页图的地址换成新的这一块。
    pub(super) fn readdress(meta: &mut Value, from: &str, to: &str) {
        let (old, new) = (format!("/api/doc/{from}/"), format!("/api/doc/{to}/"));
        for layer in meta["layers"].as_array_mut().into_iter().flatten() {
            if let Some(rest) = layer["src"].as_str().and_then(|src| src.strip_prefix(&old)) {
                layer["src"] = format!("{new}{rest}").into();
            }
        }
    }

    /// 原件也复制一份，同一个磁盘上不多占地方。丢了只记日志：复制出来的和原来那块一样缺原件。
    pub(super) fn copy_original(&self, from: &str, to: &str) {
        let (Some(old), Some(new)) = (self.original(from), self.original(to)) else { return };
        // 原件不会就地改写，两个名字可以是同一个文件
        if let Err(exc) = fs::hard_link(&old, &new).or_else(|_| fs::copy(&old, &new).map(drop)) {
            eprintln!("Host::copy_original：{from} 的原件没有复制成，{to} 上看不到页面：{exc}");
        }
    }

    pub(super) fn remove(&self, path: PathBuf) {
        if let Err(exc) = fs::remove_file(&path) {
            if exc.kind() != io::ErrorKind::NotFound {
                eprintln!("Host::remove：删不掉 {}：{exc}", path.display());
            }
        }
    }

    /// 文档板还没有缩略图时，拿原件的第一页当封面：让外面的人去画这个地址。
    pub(super) fn cover(&self, board: &str) -> Option<Reply> {
        let to = format!("/api/doc/{board}/0?w=420");
        self.original(board)?.is_file().then(|| Reply { status: 307, kind: "text/plain", body: to.into() })
    }
}
