//! 现在的 `.wbz`（docs/format.md，版本 1 到 4）：读进来，写出去。

use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::sync::Arc;

use base64::{engine::general_purpose::STANDARD, Engine};
use flate2::{read::ZlibDecoder, write::ZlibEncoder, Compression};
use serde::{Serialize, Serializer};
use serde_json::Value;

use crate::board::Board;
use crate::clock::Stamp;
use crate::item::{Body, Draft, Filed, Item};
use crate::meta::Meta;
use crate::pages;
use crate::things::{parse_json, PICTURE};
use crate::words::fingerprint;

/// 能读的最高版本。有不认识的种类的写成再高一版，旧版应用只读打开，不会存坏
const VERSION: i64 = 4;

/// 解开的一份文件。
pub struct Opened {
    pub version: i64,
    pub meta: Value,
    pub strokes: Vec<Value>,
    /// 从内容算出来的号
    replica: u64,
}

pub fn open(blob: &[u8]) -> Result<Opened, String> {
    let mut plain = Vec::new();
    ZlibDecoder::new(blob).read_to_end(&mut plain).map_err(|exc| format!("文件已损坏：{exc}"))?;
    let text = std::str::from_utf8(&plain).map_err(|exc| format!("文件已损坏：{exc}"))?;
    let payload = parse_json(text).map_err(|exc| format!("文件已损坏：{exc}"))?;
    let version =
        payload.get("v").map_or(Some(1), Value::as_i64).filter(|v| *v <= VERSION).ok_or("由更新的版本写入")?;
    let meta =
        payload.get("meta").filter(|meta| meta.is_object()).cloned().unwrap_or(Value::Object(Default::default()));
    let strokes = payload.get("strokes").and_then(Value::as_array).cloned().unwrap_or_default();

    // 号从内容算：同一个文件在两台上导入，得到的改动一模一样，合并时不会变成两份。内容差一点号就不同，
    // 两份各自的改动都还认得出来。最高位留给文字（words::seed）
    Ok(Opened { version, meta, strokes, replica: (fingerprint(plain) >> 1).max(1) })
}

/// 文件里读不出来的一笔都没有才收：少一笔也不能悄悄丢。
pub fn import(id: &str, blob: &[u8], epoch: String, now_ms: u64) -> Result<Board, String> {
    let Opened { version, meta: mut raw_meta, strokes: raw_strokes, replica } = open(blob)?;
    let updated = raw_meta.get("updated").and_then(Value::as_f64).unwrap_or(0.0);
    let at = Stamp::from_ms((updated.max(0.001) * 1000.0) as u64, replica);
    let added = pages::split(&mut raw_meta);
    let meta = Meta::lenient(&raw_meta, version, at, now_ms as f64 / 1000.0);
    let mut board = Board::new(id, epoch, meta).with_pages(added, at);
    for (index, raw) in raw_strokes.iter().enumerate() {
        let item = Draft::parse(raw, true).and_then(|draft| draft.placed(board.layout(), None)).and_then(|draft| {
            let n = draft.n.unwrap_or(index as i64);
            Item::new(draft, n, at)
        });
        board.keep(Arc::new(item.ok_or_else(|| format!("第 {} 笔读不出来", index + 1))?));
    }
    board.version = 1;
    Ok(board)
}

struct File<'a> {
    board: &'a Board,
    /// 带上收过的操作编号
    cids: bool,
    /// 用到的图片，`(名字, 文件内容)`
    pictures: Vec<(String, Vec<u8>)>,
}

impl Serialize for File<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let shown = self.board.shown();
        let mut map = to.serialize_map(None)?;
        // 每种内容要几版才认识，取最大的：只有笔迹的旧版应用照常打开
        let version = |item: &&Arc<Item>| match &item.body {
            Body::Text(_) => 3,
            Body::Thing(thing) if &*thing.rest.value.tool == PICTURE => 4,
            Body::Thing(_) => VERSION + 1,
            _ => 2,
        };
        map.serialize_entry("v", &shown.iter().map(version).max().unwrap_or(2))?;
        map.serialize_entry("meta", &self.board.shown_meta())?;
        map.serialize_entry(
            "strokes",
            &shown.into_iter().map(|item| Filed(item, self.board.shift(item))).collect::<Vec<_>>(),
        )?;
        if self.cids {
            map.serialize_entry("cids", &self.board.cids().collect::<Vec<_>>())?;
        }
        if !self.pictures.is_empty() {
            let packed: BTreeMap<_, _> = self.pictures.iter().map(|(src, body)| (src, STANDARD.encode(body))).collect();
            map.serialize_entry("pictures", &packed)?;
        }
        map.end()
    }
}

pub fn export(board: &Board) -> Vec<u8> {
    export_with_pictures(board, |_| None)
}

/// 发给别人、换一台设备的：用到的图片也在里面，一个文件就够。`read` 读一张图，不在的就没有它。
pub fn export_with_pictures(board: &Board, read: impl Fn(&str) -> Option<Vec<u8>>) -> Vec<u8> {
    let src = |item: &Arc<Item>| match &item.body {
        Body::Thing(thing) if &*thing.rest.value.tool == PICTURE => {
            let own: Value = serde_json::from_str(&thing.rest.value.own).ok()?;
            Some(own["src"].as_str()?.to_owned())
        }
        _ => None,
    };
    let used: BTreeSet<String> = board.shown().into_iter().filter_map(src).collect();
    let pictures = used
        .into_iter()
        .filter_map(|src| {
            let body = read(&src)?;
            Some((src, body))
        })
        .collect();
    pack(&File { board, cids: false, pictures })
}

/// 发给配对的 Mac 的：带上收过的操作编号，网页换过去再发一遍时它认得出来。
pub fn export_with_cids(board: &Board) -> Vec<u8> {
    pack(&File { board, cids: true, pictures: Vec::new() })
}

fn pack(file: &File) -> Vec<u8> {
    let mut packer = ZlibEncoder::new(Vec::new(), Compression::new(6));
    serde_json::to_writer(&mut packer, file).expect("都是能写成 JSON 的值");
    packer.flush().and_then(|()| packer.finish()).expect("写进内存不会失败")
}
