//! 现在的 `.wbz`（docs/format.md，版本 1 到 3）：读进来，写出去。

use std::io::{Read, Write};
use std::sync::Arc;

use flate2::{read::ZlibDecoder, write::ZlibEncoder, Compression};
use serde::{Serialize, Serializer};
use serde_json::Value;

use crate::board::Board;
use crate::clock::Stamp;
use crate::item::{Body, Draft, Filed, Item};
use crate::meta::Meta;
use crate::pages;
use crate::words::fingerprint;

const VERSION: i64 = 3;

/// 文件里读不出来的一笔都没有才收：少一笔也不能悄悄丢。
pub fn import(id: &str, blob: &[u8], epoch: String, now_ms: u64) -> Result<Board, String> {
    let mut plain = Vec::new();
    ZlibDecoder::new(blob).read_to_end(&mut plain).map_err(|exc| format!("文件已损坏：{exc}"))?;
    let payload: Value = serde_json::from_slice(&plain).map_err(|exc| format!("文件已损坏：{exc}"))?;
    let version =
        payload.get("v").map_or(Some(1), Value::as_i64).filter(|v| *v <= VERSION).ok_or("由更新的版本写入")?;
    let mut raw_meta =
        payload.get("meta").filter(|meta| meta.is_object()).cloned().unwrap_or(Value::Object(Default::default()));
    let raw_strokes = payload.get("strokes").and_then(Value::as_array).cloned().unwrap_or_default();

    // 号从内容算：同一个文件在两台上导入，得到的改动一模一样，合并时不会变成两份。内容差一点号就不同，
    // 两份各自的改动都还认得出来。最高位留给文字（words::seed）
    let replica = (fingerprint(plain) >> 1).max(1);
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

struct File<'a>(&'a Board);

impl Serialize for File<'_> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        let shown = self.0.shown();
        let has_text = shown.iter().any(|item| matches!(item.body, Body::Text(_)));
        let mut map = to.serialize_map(Some(3))?;
        // 没有文字框的写成 2，旧版应用照常打开
        map.serialize_entry("v", &if has_text { 3 } else { 2 })?;
        map.serialize_entry("meta", &self.0.shown_meta())?;
        map.serialize_entry(
            "strokes",
            &shown.into_iter().map(|item| Filed(item, self.0.shift(item))).collect::<Vec<_>>(),
        )?;
        map.end()
    }
}

pub fn export(board: &Board) -> Vec<u8> {
    let mut packer = ZlibEncoder::new(Vec::new(), Compression::new(6));
    serde_json::to_writer(&mut packer, &File(board)).expect("都是能写成 JSON 的值");
    packer.flush().and_then(|()| packer.finish()).expect("写进内存不会失败")
}
