//! 文字框里的字。只有这个文件用 Loro，换库只改这里。
//!
//! 每个文字框自己一份 Loro 文档，平时只留编码后的字节和算好的纯文字：打开白板、画、导出都不碰库，
//! 真的有两台同时改了同一个框才载入合并。字节里总带着这个框的全部历史，所以收到就能合，
//! 不用等前面的消息。

use std::sync::Arc;

use loro::{ExpandType, ExportMode, LoroDoc, LoroText, StyleConfig, StyleConfigMap, TextDelta, UpdateOptions};

use crate::clock::{Dots, Stamp};

const BOLD: &str = "b";

#[derive(Clone, Debug)]
pub struct Words {
    /// 哪些改动已经在里面。一边全都见过另一边的，直接拿新的那份。
    pub heads: Dots,
    pub blob: Arc<[u8]>,
    pub plain: Arc<str>,
    /// 粗体区间 `[起, 止, ...]`，UTF-16 位置，和线上的 `b` 一样
    pub bold: Arc<[u32]>,
}

fn blank() -> (LoroDoc, LoroText) {
    let doc = LoroDoc::new();
    let mut styles = StyleConfigMap::new();
    // 紧挨着粗体打的字粗不粗由打字的那台说了算，不自动跟着变粗
    styles.insert(BOLD.into(), StyleConfig { expand: ExpandType::None });
    doc.config_text_style(styles);
    let text = doc.get_text("t");
    (doc, text)
}

/// 第一份内容用的号从内容算出来：两台各自导入同一个文件，或者同一条新建送到了两台，
/// 做出来的是同一份历史，合并时不会变成两遍。
fn seed(id: &str, plain: &str, bold: &[u32]) -> u64 {
    let numbers = bold.iter().flat_map(|one| one.to_le_bytes());
    let hash = fingerprint(id.bytes().chain([0xff]).chain(plain.bytes()).chain([0xff]).chain(numbers));
    // 最高位是 1 的留给它，设备的号最高位都是 0（见 clock::Stamp）；全 1 是 Loro 保留的
    (hash | 1 << 63) & !1
}

/// FNV-1a，64 位。两台设备、不同版本算出来必须一样，所以不用标准库的（它不保证）。
pub fn fingerprint(bytes: impl IntoIterator<Item = u8>) -> u64 {
    bytes.into_iter().fold(0xcbf2_9ce4_8422_2325, |hash, byte| (hash ^ u64::from(byte)).wrapping_mul(0x0100_0000_01b3))
}

fn read(text: &LoroText) -> (Arc<str>, Arc<[u32]>) {
    let (mut plain, mut bold, mut at) = (String::new(), Vec::<u32>::new(), 0u32);
    for part in text.to_delta() {
        let TextDelta::Insert { insert, attributes } = part else { continue };
        let end = at + insert.encode_utf16().count() as u32;
        if attributes.is_some_and(|all| all.get(BOLD).is_some_and(|value| *value == true.into())) {
            match bold.last_mut() {
                Some(last) if *last == at => *last = end,
                _ => bold.extend([at, end]),
            }
        }
        plain.push_str(&insert);
        at = end;
    }
    (plain.into(), bold.into())
}

fn embolden(text: &LoroText, bold: &[u32]) -> Option<()> {
    let length = text.len_utf16();
    let flags = |ranges: &[u32]| {
        let mut out = vec![false; length];
        for range in ranges.chunks_exact(2) {
            out[(range[0] as usize).min(length)..(range[1] as usize).min(length)].fill(true);
        }
        out
    };
    let (have, want) = (flags(&read(text).1), flags(bold));
    let mut start = 0;
    while start < length {
        let end = (start..length).find(|&i| (have[i], want[i]) != (have[start], want[start])).unwrap_or(length);
        match (have[start], want[start]) {
            (false, true) => text.mark_utf16(start..end, BOLD, true).ok()?,
            (true, false) => text.unmark_utf16(start..end, BOLD).ok()?,
            _ => {}
        }
        start = end;
    }
    Some(())
}

impl Words {
    pub fn new(id: &str, plain: &str, bold: &[u32], at: Stamp) -> Option<Words> {
        let (doc, text) = blank();
        doc.set_peer_id(seed(id, plain, bold)).ok()?;
        text.insert(0, plain).ok()?;
        embolden(&text, bold)?;
        Self::pack(&doc, &text, Dots::of(at))
    }

    fn load(&self) -> Option<(LoroDoc, LoroText)> {
        let (doc, text) = blank();
        doc.import(&self.blob).ok()?;
        Some((doc, text))
    }

    fn pack(doc: &LoroDoc, text: &LoroText, heads: Dots) -> Option<Words> {
        doc.commit();
        let (plain, bold) = read(text);
        Some(Words { heads, blob: doc.export(ExportMode::all_updates()).ok()?.into(), plain, bold })
    }

    /// 本机的一次改动。`change` 直接改库里的文字。
    fn change(&self, at: Stamp, change: impl FnOnce(&LoroText) -> Option<()>) -> Option<Words> {
        let (doc, text) = self.load()?;
        doc.set_peer_id(at.replica).ok()?;
        change(&text)?;
        let mut heads = self.heads.clone();
        heads.raise(at);
        Self::pack(&doc, &text, heads)
    }

    /// 换成 `plain`、`bold`：只有不一样的字算改动。没有变化返回 `Ok(None)`。
    pub fn update(&self, at: Stamp, plain: &str, bold: &[u32]) -> Option<Option<Words>> {
        if *self.plain == *plain && *self.bold == *bold {
            return Some(None);
        }
        // 默认的比法为了少分几段，会把中间没动过的字也删了重打；另一台正好删了那个字，它就又回来了
        let options = UpdateOptions { timeout_ms: Some(200.0), use_refined_diff: false };
        self.change(at, |text| {
            if text.to_string() != plain && text.update(plain, options).is_err() {
                // 差得太多、比不完：整段换掉。别人同时打的字不在删掉的里面，照样留着
                text.delete(0, text.len_unicode()).ok()?;
                text.insert(0, plain).ok()?;
            }
            embolden(text, bold)
        })
        .map(Some)
    }

    /// 在 `at_utf16` 处删掉 `delete` 个、再插进 `insert`（都按 UTF-16 数）。原生界面知道光标在哪，用这个。
    pub fn splice(&self, at: Stamp, at_utf16: usize, delete: usize, insert: &str) -> Option<Words> {
        self.change(at, |text| text.splice_utf16(at_utf16, delete, insert).ok())
    }

    /// 合进另一份。返回 None 表示那份里没有新的；`Err` 表示那份读不出来。
    pub fn join(&self, other: &Words) -> Result<Option<Words>, String> {
        if self.heads.covers(&other.heads) {
            return Ok(None);
        }
        if other.heads.covers(&self.heads) {
            return Ok(Some(other.clone()));
        }
        let (doc, text) = self.load().ok_or("本机的文字读不出来")?;
        doc.import(&other.blob).map_err(|exc| format!("收到的文字读不出来：{exc}"))?;
        let mut heads = self.heads.clone();
        heads.join(&other.heads);
        Self::pack(&doc, &text, heads).map(Some).ok_or_else(|| "合并后的文字存不下来".into())
    }

    /// 从收到的字节重新算一遍，和随它送来的纯文字对得上才收。
    pub fn is_sound(&self) -> bool {
        self.load().is_some_and(|(_, text)| read(&text) == (self.plain.clone(), self.bold.clone()))
    }
}
