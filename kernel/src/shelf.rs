//! 白板库里不属于哪一块白板的几样：排列的先后、文件夹、现在是哪一块。存在 `library.json`。
//!
//! 只在本机：先后和现在是哪一块，每台设备各是各的；文件夹的名字也写在里面的白板上（`data.folder`），
//! 这个文件坏了、丢了，只少几个空文件夹。

use std::io;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use crate::disk;

const FOLDER_NAME: usize = 64;

pub struct Shelf {
    path: PathBuf,
    pub order: Vec<String>,
    pub folders: Vec<String>,
    pub current: String,
    dirty: bool,
}

/// 规整文件夹的名字，同 whiteboard/models.py 的 sanitize_folder。空的是没归类。
pub fn folder_name(raw: Option<&Value>) -> String {
    raw.and_then(Value::as_str).unwrap_or_default().trim().chars().take(FOLDER_NAME).collect()
}

pub fn folder_of(meta: &Value) -> String {
    folder_name(meta["data"].get("folder"))
}

pub fn trashed_at(meta: &Value) -> Option<f64> {
    meta["data"].get("trashed").and_then(Value::as_f64)
}

pub fn id_of(meta: &Value) -> &str {
    meta["id"].as_str().unwrap_or_default()
}

impl Shelf {
    pub fn read(root: &Path) -> Shelf {
        let path = root.join("library.json");
        let saved = match std::fs::read(&path) {
            Ok(blob) => serde_json::from_slice(&blob).unwrap_or_else(|exc| {
                eprintln!("Shelf::read：{} 读不懂，照白板重新来：{exc}", path.display());
                Value::Null
            }),
            Err(exc) if exc.kind() == io::ErrorKind::NotFound => Value::Null,
            Err(exc) => {
                eprintln!("Shelf::read：{} 读不出来，照白板重新来：{exc}", path.display());
                Value::Null
            }
        };
        let texts = |key: &str| -> Vec<String> {
            let list = saved[key].as_array().into_iter().flatten();
            list.filter_map(|one| one.as_str().map(str::to_owned)).collect()
        };
        Shelf {
            order: texts("order"),
            folders: texts("folders"),
            current: saved["current"].as_str().unwrap_or_default().into(),
            dirty: false,
            path,
        }
    }

    /// 有改动就存。没存成的下次再存。
    pub fn save(&mut self) -> io::Result<()> {
        if self.dirty {
            let saved = json!({"order": self.order, "folders": self.folders, "current": self.current});
            disk::write_whole(&self.path, saved.to_string().as_bytes())?;
            self.dirty = false;
        }
        Ok(())
    }

    /// 按界面上的先后排：排过的按排好的，其余的新建的在前。
    pub fn sort(&self, metas: &mut [Value]) {
        let place = |meta: &Value| self.order.iter().position(|id| id == id_of(meta));
        let made = |meta: &Value| -meta["created"].as_f64().unwrap_or_default();
        metas.sort_by(|a, b| place(a).cmp(&place(b)).then(made(a).total_cmp(&made(b))));
    }

    pub fn select(&mut self, id: &str) {
        self.dirty |= self.current != id;
        self.current = id.into();
    }

    pub fn put_front(&mut self, id: &str) {
        self.order.retain(|one| one != id);
        self.order.insert(0, id.into());
        self.dirty = true;
    }

    /// `metas` 是排好的全部白板。
    pub fn put_after(&mut self, id: &str, after: &str, metas: &[Value]) {
        let others = metas.iter().map(id_of).filter(|one| *one != id);
        self.order = others.map(str::to_owned).collect();
        let at = self.order.iter().position(|one| one == after).map_or(0, |at| at + 1);
        self.order.insert(at, id.into());
        self.dirty = true;
    }

    /// 照 `ids` 重排。送来的是当前这一层看到的几块，它们只占原来占着的那几个位置，别的都不动。
    pub fn arrange(&mut self, ids: &Value, metas: &[Value]) -> bool {
        let mut now: Vec<&str> = metas.iter().map(id_of).collect();
        let mut wanted: Vec<&str> = Vec::new();
        for id in ids.as_array().into_iter().flatten().filter_map(Value::as_str) {
            if now.contains(&id) && !wanted.contains(&id) {
                wanted.push(id);
            }
        }
        let slots: Vec<_> = (0..now.len()).filter(|at| wanted.contains(&now[*at])).collect();
        if slots.iter().zip(&wanted).all(|(at, id)| now[*at] == *id) {
            return false;
        }
        slots.iter().zip(&wanted).for_each(|(at, id)| now[*at] = id);
        self.order = now.into_iter().map(str::to_owned).collect();
        self.dirty = true;
        true
    }

    pub fn has_folder(&self, name: &str) -> bool {
        self.folders.iter().any(|one| one == name)
    }

    pub fn add_folder(&mut self, name: &str) -> bool {
        let new = !name.is_empty() && !self.has_folder(name);
        if new {
            self.folders.push(name.into());
            self.dirty = true;
        }
        new
    }

    /// `name` 换成 `to` 这几个：一个都没有是删掉。
    pub fn change_folder(&mut self, name: &str, to: &[&str]) {
        if let Some(at) = self.folders.iter().position(|one| one == name) {
            self.folders.splice(at..=at, to.iter().map(|one| (*one).to_owned()));
            self.dirty = true;
        }
    }

    pub fn forget(&mut self, id: &str) {
        self.order.retain(|one| one != id);
        self.dirty = true;
    }
}
