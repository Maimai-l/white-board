//! 白板的元数据：名字、背景、画布、页面图片层、使用者自己的字段。字段各合各的，`data` 按键合。
//!
//! 校验规则同 packages/inksync/inksync/models.py。值按规范化的 JSON 文本存，能比相等、能排先后。

use std::collections::BTreeMap;

use serde_json::{json, Map, Value};

use crate::clock::{Dots, Have, Num, Reg, Stamp};
use crate::item::parse_color;

const MAX_CANVAS: f64 = 10_000_000.0;
const MAX_LAYERS: usize = 1000;
const MAX_SRC: usize = 512;
const MAX_DATA: usize = 16 * 1024;

#[derive(Clone, Debug)]
pub struct Meta {
    /// 每个号最后一次动它
    pub log: Dots,
    /// 删整块白板的人见过的改动，删除这一下自己也算在内。规则和单独一笔一样（item.rs）
    pub seen: Have,
    pub created: Reg<Num>,
    /// 最近一次改动的时间，只取最大的。不算元数据的改动，跟着每一段改动单独送（wire.rs）
    pub updated: Num,
    /// name、canvas、background、layers
    pub parts: BTreeMap<Box<str>, Reg<Box<str>>>,
    /// 值为 None 的是删掉的键
    pub data: BTreeMap<Box<str>, Reg<Option<Box<str>>>>,
}

fn number(raw: Option<&Value>) -> Option<f64> {
    raw.and_then(Value::as_f64)
}

/// 取两位小数，和 Python 的 round(x, 2) 一样按真实值取近，逢半取偶。
pub fn cents(value: f64) -> f64 {
    format!("{value:.2}").parse().unwrap_or(value)
}

pub fn canvas(raw: &Value) -> Option<Value> {
    let raw = raw.as_object()?;
    let size = |key| number(raw.get(key)).filter(|v| (1.0..=MAX_CANVAS).contains(v)).map(cents);
    match raw.get("mode").map_or(Some("infinite"), Value::as_str)? {
        "infinite" => Some(json!({"mode": "infinite"})),
        "column" => Some(json!({"mode": "column", "width": size("width")?})),
        "fixed" => Some(json!({"mode": "fixed", "width": size("width")?, "height": size("height")?})),
        _ => None,
    }
}

pub fn background(raw: Option<&Value>) -> Value {
    let pattern = raw.and_then(|raw| raw.as_str().or_else(|| raw.get("pattern")?.as_str()));
    let known = pattern.filter(|one| ["blank", "grid", "lines", "dots"].contains(one)).unwrap_or("grid");
    let mut out = json!({"pattern": known});
    if let Some(paper) = raw.and_then(|raw| raw.get("paper")?.as_str()).filter(|one| parse_color(one).is_some()) {
        out["paper"] = json!(paper.to_lowercase());
    }
    out
}

fn is_local(src: &str) -> bool {
    let path = src.split('?').next().unwrap_or_default();
    (1..=MAX_SRC).contains(&src.chars().count())
        && src.starts_with('/')
        && !src.starts_with("//")
        && !src.contains('\\')
        && !path.contains(':')
        && !src.chars().any(|one| (one as u32) < 32)
        && !path.split('/').any(|part| part == "." || part == "..")
}

fn layer(raw: &Value) -> Option<Value> {
    raw.as_object()?;
    let sheet = raw.get("sheet") == Some(&Value::Bool(true));
    let mut out = Map::new();
    match raw.get("src").filter(|src| !src.is_null()) {
        None if sheet => {}
        src => {
            out.insert("src".into(), src?.as_str().filter(|src| is_local(src))?.into());
        }
    }
    for key in ["x", "y"] {
        let value = raw.get(key).map_or(Some(0.0), Value::as_f64).filter(|v| v.abs() <= MAX_CANVAS)?;
        out.insert(key.into(), cents(value).into());
    }
    let size = |raw: &Value| raw.as_f64().filter(|v| (1.0..=MAX_CANVAS).contains(v)).map(cents);
    out.insert("width".into(), size(raw.get("width")?)?.into());
    if let Some(height) = raw.get("height").filter(|height| !height.is_null()) {
        out.insert("height".into(), size(height)?.into());
    }
    if raw.get("z").and_then(Value::as_str) == Some("above") {
        out.insert("z".into(), "above".into());
    }
    if sheet {
        out.insert("sheet".into(), true.into());
    }
    Some(out.into())
}

/// 任何一层不合法就整份不收。
pub fn layers(raw: Option<&Value>) -> Option<Value> {
    let Some(raw) = raw.filter(|raw| !raw.is_null()) else { return Some(json!([])) };
    let raw = raw.as_array().filter(|raw| raw.len() <= MAX_LAYERS)?;
    raw.iter().map(layer).collect::<Option<Vec<_>>>().map(Value::from)
}

fn data(raw: Option<&Value>) -> Option<Map<String, Value>> {
    let Some(raw) = raw.filter(|raw| !raw.is_null()) else { return Some(Map::new()) };
    let raw = raw.as_object()?;
    (raw.is_empty() || Value::from(raw.clone()).to_string().len() <= MAX_DATA).then(|| raw.clone())
}

fn name(raw: Option<&Value>) -> Value {
    raw.and_then(Value::as_str).unwrap_or_default().trim().chars().take(64).collect::<String>().into()
}

fn text(value: &Value) -> Box<str> {
    value.to_string().into()
}

/// 1.0.x 的元数据换成现在的字段，同 models.convert_v1_meta。文档页的图片层由应用补上。
fn from_v1(raw: &Value) -> Value {
    let mut out = Map::new();
    for key in ["id", "name", "created", "updated"] {
        out.extend(raw.get(key).map(|value| (key.to_owned(), value.clone())));
    }
    let mut fields = raw.get("data").and_then(Value::as_object).cloned().unwrap_or_default();
    let doc = raw.get("doc").filter(|doc| doc.is_object());
    let canvas = match (raw.get("kind").and_then(Value::as_str), doc) {
        (Some("note"), _) => json!({"mode": "column", "width": 1000.0}),
        (Some("doc"), Some(doc)) => {
            fields.insert("doc".into(), doc.clone());
            extent(doc.get("pages")).unwrap_or(json!({"mode": "infinite"}))
        }
        _ => json!({"mode": "infinite"}),
    };
    out.insert("canvas".into(), canvas);
    out.insert("background".into(), raw.get("background").cloned().unwrap_or(json!("grid")));
    if let Some(under) = raw.get("underlay").filter(|under| under.get("src").is_some()) {
        out.insert("layers".into(), json!([{"src": under["src"], "x": 0, "y": 0, "width": under.get("width")}]));
    }
    for key in ["folder", "app"] {
        if let Some(value) = raw.get(key).and_then(Value::as_str).filter(|value| !value.is_empty()) {
            fields.insert(key.into(), value.into());
        }
    }
    out.insert("data".into(), fields.into());
    out.into()
}

fn extent(pages: Option<&Value>) -> Option<Value> {
    let sizes = pages?.as_array()?.iter().map(|page| {
        let page = page.as_array().filter(|page| page.len() == 2)?;
        Some((page[0].as_f64().filter(|v| *v > 0.0)?, page[1].as_f64().filter(|v| *v > 0.0)?))
    });
    let sizes = sizes.collect::<Option<Vec<_>>>().filter(|sizes| !sizes.is_empty())?;
    let width = sizes.iter().map(|size| size.0).fold(0.0, f64::max);
    let height = sizes.iter().map(|size| size.1).sum::<f64>() + 24.0 * (sizes.len() - 1) as f64;
    Some(json!({"mode": "fixed", "width": width, "height": height}))
}

impl Meta {
    /// 还没收到元数据时先用的，来了什么都能盖过它。
    pub fn blank() -> Meta {
        let mut meta = Self::lenient(&json!({"canvas": {}}), 2, Stamp::default(), 0.0);
        meta.log = Dots::default();
        meta
    }

    /// 按 `create` 新建；不合法时返回 None。
    pub fn create(spec: &Value, at: Stamp, now: f64) -> Option<Meta> {
        spec.as_object()?;
        let canvas = canvas(spec.get("canvas").unwrap_or(&json!({"mode": "infinite"})))?;
        Some(Self::build(
            name(spec.get("name")),
            canvas,
            background(spec.get("background")),
            layers(spec.get("layers"))?,
            data(spec.get("data"))?,
            now,
            now,
            at,
        ))
    }

    /// 读文件里的元数据：坏了的部分换成默认值，不能因为一项坏了整块打不开。
    pub fn lenient(raw: &Value, version: i64, at: Stamp, now: f64) -> Meta {
        let converted = (version == 1 || raw.get("canvas").is_none()).then(|| from_v1(raw));
        let raw = converted.as_ref().unwrap_or(raw);
        let created = number(raw.get("created")).unwrap_or(now);
        let canvas = raw.get("canvas").and_then(canvas).unwrap_or(json!({"mode": "infinite"}));
        Self::build(
            name(raw.get("name")),
            canvas,
            background(raw.get("background")),
            layers(raw.get("layers")).unwrap_or(json!([])),
            data(raw.get("data")).unwrap_or_default(),
            created,
            number(raw.get("updated")).unwrap_or(created),
            at,
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn build(
        name: Value,
        canvas: Value,
        background: Value,
        layers: Value,
        data: Map<String, Value>,
        created: f64,
        updated: f64,
        at: Stamp,
    ) -> Meta {
        let parts = [("name", name), ("canvas", canvas), ("background", background), ("layers", layers)];
        Meta {
            log: Dots::of(at),
            seen: Have::default(),
            created: Reg::new(at, Num(created)),
            updated: Num(updated),
            parts: parts.iter().map(|(key, value)| ((*key).into(), Reg::new(at, text(value)))).collect(),
            data: data.iter().map(|(key, value)| (key.as_str().into(), Reg::new(at, Some(text(value))))).collect(),
        }
    }

    fn put(&mut self, at: Stamp, key: &str, value: &Value) -> bool {
        self.parts.get_mut(key).is_some_and(|part| part.set(at, text(value)))
    }

    fn put_data(&mut self, at: Stamp, key: &str, value: &Value) -> bool {
        let value = (!value.is_null()).then(|| text(value));
        match self.data.get_mut(key) {
            Some(old) => old.set(at, value),
            None if value.is_none() => false,
            None => self.data.insert(key.into(), Reg::new(at, value)).is_none(),
        }
    }

    fn touched(&mut self, at: Stamp, changed: bool) -> bool {
        if changed {
            self.log.raise(at);
        }
        changed
    }

    /// 合并一个 `meta` 操作的内容。不合法返回 None，什么都不改；否则返回有没有变。
    pub fn patch(&mut self, patch: &Value, at: Stamp) -> Option<bool> {
        let patch = patch.as_object()?;
        let mut parts = Vec::new();
        if let Some(raw) = patch.get("name") {
            raw.as_str()?;
            parts.push(("name", name(Some(raw))));
        }
        if let Some(raw) = patch.get("background") {
            parts.push(("background", background(Some(raw))));
        }
        if let Some(raw) = patch.get("layers") {
            parts.push(("layers", layers(Some(raw))?));
        }
        let fields = patch.get("data").map_or(Some(Map::new()), |raw| raw.as_object().cloned())?;
        let mut next = self.clone();
        let mut changed = parts.iter().fold(false, |sum, (key, value)| next.put(at, key, value) | sum);
        changed |= fields.iter().fold(false, |sum, (key, value)| next.put_data(at, key, value) | sum);
        data(next.json("").get("data"))?;
        next.touched(at, changed);
        *self = next;
        Some(changed)
    }

    /// 整块替换时换成另一份（包括画布）。
    pub fn become_like(&mut self, other: &Meta, at: Stamp) -> bool {
        let mut changed = false;
        for (key, part) in &other.parts {
            changed |= self.parts.get_mut(key).is_some_and(|mine| mine.set(at, part.value.clone()));
        }
        let gone: Vec<_> = self.data.keys().filter(|key| !other.data.contains_key(*key)).cloned().collect();
        for key in gone {
            changed |= self.put_data(at, &key, &Value::Null);
        }
        for (key, part) in &other.data {
            match self.data.get_mut(key) {
                Some(mine) => changed |= mine.set(at, part.value.clone()),
                None => changed |= self.data.insert(key.clone(), Reg::new(at, part.value.clone())).is_none(),
            }
        }
        self.touched(at, changed)
    }

    pub fn join(&mut self, other: &Meta) -> bool {
        let mut changed = self.log.join(&other.log);
        changed |= self.seen.join(&other.seen) | self.created.join(&other.created);
        for (key, part) in &other.parts {
            changed |= join_key(&mut self.parts, key, part);
        }
        for (key, part) in &other.data {
            changed |= join_key(&mut self.data, key, part);
        }
        changed
    }

    pub fn json(&self, id: &str) -> Value {
        let parse = |text: &str| serde_json::from_str::<Value>(text).unwrap_or(Value::Null);
        let mut out = Map::new();
        out.insert("id".into(), id.into());
        out.insert("created".into(), self.created.value.0.into());
        out.insert("updated".into(), self.updated.0.into());
        out.extend(self.parts.iter().map(|(key, part)| (key.to_string(), parse(&part.value))));
        let live = self.data.iter().filter_map(|(key, part)| Some((key.to_string(), parse(part.value.as_ref()?))));
        out.insert("data".into(), live.collect::<Map<_, _>>().into());
        out.into()
    }
}

fn join_key<T: Ord + Clone>(mine: &mut BTreeMap<Box<str>, Reg<T>>, key: &str, theirs: &Reg<T>) -> bool {
    match mine.get_mut(key) {
        Some(mine) => mine.join(theirs),
        None => mine.insert(key.into(), theirs.clone()).is_none(),
    }
}
