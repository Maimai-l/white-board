//! 文字框里的字。每个框自己一份合并库的文档，平时只留编码后的字节和算好的纯文字：打开白板、画、导出都不碰库，
//! 真的有两台同时改了同一个框才载入合并。字节里总带着这个框的全部历史，所以收到就能合，不用等前面的消息。
//!
//! 只有 `doc.rs` 用库（yrs，README.zh-CN.md「为什么是 yrs」），换库只改它。它提供一个 `Doc`：`new`、`load`、`insert`、
//! `remove`、`bold`、`import`、`read`、`export`，位置都按 UTF-16 数。

mod diff;
mod doc;

use std::sync::Arc;

use crate::clock::{Dots, Stamp};
use doc::Doc;

pub use diff::script;

/// 粗体的标记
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

/// 这份文档里接下来的改动记在谁名下。
#[derive(Clone, Copy)]
enum Peer {
    /// 第一份内容，号从内容算出来：两台各自导入同一个文件，或者同一条新建送到了两台，做出来的是同一份历史，
    /// 合并时不会变成两遍
    First(u64),
    Device(u64),
    /// 只合并、只看，不改
    Nobody,
}

impl Peer {
    /// 库里的号最多 `bits` 位。最高一位分开两种，不会撞上；全 0 和全 1 不用。
    fn number(self, bits: u32) -> u64 {
        let top = 1 << (bits - 1);
        match self {
            Peer::First(hash) => (hash % (top - 1)) | top,
            Peer::Device(replica) => (replica % top).max(1),
            Peer::Nobody => 1,
        }
    }
}

/// FNV-1a，64 位。两台设备、不同版本算出来必须一样，所以不用标准库的（它不保证）。
pub fn fingerprint(bytes: impl IntoIterator<Item = u8>) -> u64 {
    bytes.into_iter().fold(0xcbf2_9ce4_8422_2325, |hash, byte| (hash ^ u64::from(byte)).wrapping_mul(0x0100_0000_01b3))
}

fn units(text: &str) -> usize {
    text.encode_utf16().count()
}

/// 把粗体改成 `want`，只动不一样的地方。
fn embolden(doc: &Doc, want: &[u32]) -> Option<()> {
    let (plain, have) = doc.read();
    let length = units(&plain);
    let flags = |ranges: &[u32]| {
        let mut out = vec![false; length];
        for range in ranges.chunks_exact(2) {
            out[(range[0] as usize).min(length)..(range[1] as usize).min(length)].fill(true);
        }
        out
    };
    let (have, want) = (flags(&have), flags(want));
    let mut start = 0;
    while start < length {
        let end = (start..length).find(|&i| (have[i], want[i]) != (have[start], want[start])).unwrap_or(length);
        if have[start] != want[start] {
            doc.bold(start, end - start, want[start])?;
        }
        start = end;
    }
    Some(())
}

/// 首尾相接的粗体段并成一段，库里可能分成几段。
fn joined(parts: impl IntoIterator<Item = (String, bool)>) -> (Arc<str>, Arc<[u32]>) {
    let (mut plain, mut bold, mut at) = (String::new(), Vec::<u32>::new(), 0);
    for (part, is_bold) in parts {
        let end = at + units(&part) as u32;
        if is_bold && end > at {
            match bold.last_mut() {
                Some(last) if *last == at => *last = end,
                _ => bold.extend([at, end]),
            }
        }
        plain.push_str(&part);
        at = end;
    }
    (plain.into(), bold.into())
}

/// 都从 `base` 改出来的两份，合成一份。网页发来的是整份字，不知道别人改过时用这个。
pub fn merge(base: (&str, &[u32]), now: (&str, &[u32]), new: (&str, &[u32])) -> Option<(String, Vec<u32>)> {
    if now == base || now == new {
        return Some((new.0.to_owned(), new.1.to_vec()));
    }
    if new == base {
        return Some((now.0.to_owned(), now.1.to_vec()));
    }
    let start = Words::new("", base.0, base.1, Stamp { time: 1, replica: 1 })?;
    let one = start.update(Stamp { time: 2, replica: 2 }, now.0, now.1)??;
    let other = start.update(Stamp { time: 2, replica: 3 }, new.0, new.1)??;
    let both = one.join(&other).ok()??;
    Some((both.plain.to_string(), both.bold.to_vec()))
}

/// 同一步字两边各做了一遍：`one`、`other` 都从 `base` 改出来，一边的每一步另一边都有，打的字一样或者只是前面一段。
/// 返回只算一遍的样子；不是这样的返回 None。
///
/// 离开 Wi-Fi 的那一刻会这样：Mac 收下了刚打的几个字，iPad 还没同步到，就在自己的库里又做了一遍。
pub fn once(base: &str, one: &str, other: &str) -> Option<String> {
    if one == base || other == base {
        return None;
    }
    let (few, many) = (diff::script(base, one), diff::script(base, other));
    let (few, mut many) = if few.len() <= many.len() { (few, many) } else { (many, few) };
    for step in few {
        let same = many.iter_mut().find(|own| (own.at, own.delete) == (step.at, step.delete))?;
        if step.insert.starts_with(same.insert) {
            same.insert = step.insert;
        } else if !same.insert.starts_with(step.insert) {
            return None;
        }
    }
    let base: Vec<u16> = base.encode_utf16().collect();
    let (mut out, mut from) = (Vec::with_capacity(base.len()), 0);
    for step in many {
        out.extend_from_slice(&base[from..step.at]);
        out.extend(step.insert.encode_utf16());
        from = step.at + step.delete;
    }
    out.extend_from_slice(&base[from..]);
    String::from_utf16(&out).ok()
}

/// `new` 里有、`old` 里没有的字：插在 `old` 的哪里（UTF-16）、插什么，位置大的在前。`old` 多的不算删掉。
pub fn added<'a>(old: &str, new: &'a str) -> Vec<(usize, &'a str)> {
    let steps = diff::script(old, new).into_iter().rev().filter(|step| !step.insert.is_empty());
    steps.map(|step| (step.at + step.delete, step.insert)).collect()
}

impl Words {
    pub fn new(id: &str, plain: &str, bold: &[u32], at: Stamp) -> Option<Words> {
        let numbers = bold.iter().flat_map(|one| one.to_le_bytes());
        let hash = fingerprint(id.bytes().chain([0xff]).chain(plain.bytes()).chain([0xff]).chain(numbers));
        let doc = Doc::new(Peer::First(hash))?;
        doc.insert(0, plain)?;
        embolden(&doc, bold)?;
        Self::pack(&doc, Dots::of(at))
    }

    fn pack(doc: &Doc, heads: Dots) -> Option<Words> {
        let (plain, bold) = doc.read();
        Some(Words { heads, blob: doc.export()?.into(), plain, bold })
    }

    /// 本机的一次改动。
    fn change(&self, at: Stamp, change: impl FnOnce(&Doc) -> Option<()>) -> Option<Words> {
        let doc = Doc::load(&self.blob, Peer::Device(at.replica))?;
        change(&doc)?;
        let mut heads = self.heads.clone();
        heads.raise(at);
        Self::pack(&doc, heads)
    }

    /// 换成 `plain`、`bold`：只有不一样的字算改动。没有变化返回 `Ok(None)`。
    pub fn update(&self, at: Stamp, plain: &str, bold: &[u32]) -> Option<Option<Words>> {
        if *self.plain == *plain && *self.bold == *bold {
            return Some(None);
        }
        self.change(at, |doc| {
            // 从后往前改，前面的位置就不会变
            for step in diff::script(&self.plain, plain).iter().rev() {
                doc.remove(step.at, step.delete)?;
                doc.insert(step.at, step.insert)?;
            }
            embolden(doc, bold)
        })
        .map(Some)
    }

    /// 在 `at_utf16` 处删掉 `delete` 个、再插进 `insert`（都按 UTF-16 数）。原生界面知道光标在哪，用这个。
    /// 位置在外面、把一个字切成两半的，返回 None。
    pub fn splice(&self, at: Stamp, at_utf16: usize, delete: usize, insert: &str) -> Option<Words> {
        let edges = || {
            let mut place = 0;
            let ends = self.plain.chars().map(move |one| {
                place += one.len_utf16();
                place
            });
            std::iter::once(0).chain(ends)
        };
        let end = at_utf16.checked_add(delete)?;
        (edges().any(|one| one == at_utf16) && edges().any(|one| one == end)).then_some(())?;
        self.change(at, |doc| {
            doc.remove(at_utf16, delete)?;
            doc.insert(at_utf16, insert)
        })
    }

    /// 合进另一份。返回 None 表示那份里没有新的；`Err` 表示那份读不出来。
    pub fn join(&self, other: &Words) -> Result<Option<Words>, String> {
        if self.heads.covers(&other.heads) {
            return Ok(None);
        }
        if other.heads.covers(&self.heads) {
            return Ok(Some(other.clone()));
        }
        let doc = Doc::load(&self.blob, Peer::Nobody).ok_or("本机的文字读不出来")?;
        doc.import(&other.blob).ok_or("收到的文字读不出来")?;
        let mut heads = self.heads.clone();
        heads.join(&other.heads);
        Self::pack(&doc, heads).map(Some).ok_or_else(|| "合并后的文字存不下来".into())
    }

    /// 从收到的字节重新算一遍，和随它送来的纯文字对得上才收。
    pub fn is_sound(&self) -> bool {
        Doc::load(&self.blob, Peer::Nobody).is_some_and(|doc| doc.read() == (self.plain.clone(), self.bold.clone()))
    }
}
