//! 设备之间传的和存盘的二进制格式。两样是同一种东西：存盘就是「从头到现在的全部改动」。
//!
//! 盖章大多和这一笔新建时相同，写成一个字节；整段再用 deflate 压。

use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::sync::Arc;

use flate2::{read::DeflateDecoder, write::DeflateEncoder, Compression, Crc};

use crate::clock::{Dots, Have, Num, Reg, Stamp, MAX_TIME};
use crate::item::{is_id, Body, Breaks, Corner, Ink, Item, Mask, PageBody, Shape, TextBox};
use crate::meta::Meta;
use crate::points::{decode, get, get_signed, put, put_signed};
use crate::things::{Rest, Thing};
use crate::words::Words;

const MAGIC: &[u8; 4] = b"WBC1";
/// 解开后最大这么多，防止一条坏消息把内存撑爆
const MAX_PLAIN: u64 = 1 << 30;

/// 一块白板的一段改动。对每个号：`(from, to]` 之间动过的东西都在里面，每样都是整份现状。
///
/// 所以收到就能合，不用等前面的；重复、乱序都没有关系。只有接得上（自己已经有 `from`）时才记成
/// 「到 `to` 为止全都有」，见 [`Have::receive`]；缺的那段下次同步时会再要。
#[derive(Clone, Debug)]
pub struct Changes {
    pub board: Box<str>,
    pub from: Have,
    pub to: Have,
    /// 最近一次改动的时间，每次都带着
    pub updated: Num,
    pub meta: Option<Meta>,
    pub items: Vec<Arc<Item>>,
}

#[derive(Default)]
pub struct Writer {
    out: Vec<u8>,
    replicas: Vec<u64>,
    base: Stamp,
}

impl Writer {
    pub fn number(&mut self, value: u64) {
        put(&mut self.out, value);
    }

    pub fn bytes(&mut self, bytes: &[u8]) {
        self.number(bytes.len() as u64);
        self.out.extend_from_slice(bytes);
    }

    fn float(&mut self, value: Num) {
        self.out.extend_from_slice(&value.0.to_le_bytes());
    }

    fn replica(&mut self, replica: u64) -> u64 {
        let known = self.replicas.iter().position(|one| *one == replica);
        known.unwrap_or_else(|| {
            self.replicas.push(replica);
            self.replicas.len() - 1
        }) as u64
    }

    fn stamp(&mut self, at: Stamp) {
        if at == self.base {
            return self.number(0);
        }
        let code = self.replica(at.replica) + 1;
        self.number(code);
        put_signed(&mut self.out, at.time.wrapping_sub(self.base.time) as i64);
    }

    pub fn dots(&mut self, dots: &Dots) {
        self.number(dots.len() as u64);
        dots.iter().for_each(|one| self.stamp(*one));
    }

    pub fn have(&mut self, have: &Have) {
        self.dots(&have.upto);
        self.number(have.loose.len() as u64);
        for (id, at) in &have.loose {
            self.bytes(id.as_bytes());
            self.stamp(*at);
        }
    }

    fn meta(&mut self, meta: &Meta) {
        self.stamp(meta.created.at);
        self.base = meta.created.at;
        self.float(meta.created.value);
        self.dots(&meta.log);
        self.have(&meta.seen);
        self.number(meta.parts.len() as u64);
        for (key, part) in &meta.parts {
            self.bytes(key.as_bytes());
            self.stamp(part.at);
            self.bytes(part.value.as_bytes());
        }
        self.number(meta.data.len() as u64);
        for (key, part) in &meta.data {
            self.bytes(key.as_bytes());
            self.stamp(part.at);
            self.number(part.value.is_some().into());
            self.bytes(part.value.as_deref().unwrap_or_default().as_bytes());
        }
    }

    fn item(&mut self, item: &Item) {
        self.bytes(item.id.as_bytes());
        self.stamp(item.n.at);
        self.base = item.n.at;
        put_signed(&mut self.out, item.n.value);
        [&item.log, &item.edits, &item.seen].into_iter().for_each(|dots| self.dots(dots));
        self.stamp(item.dev.at);
        self.bytes(item.dev.value.as_bytes());
        self.stamp(item.color.at);
        self.out.extend_from_slice(&item.color.value);
        // 多数没有分过组、没有锁过：一个字节
        let plain = item.group.value.is_none() && !item.lock.value;
        if plain && item.group.at == item.n.at && item.lock.at == item.n.at {
            self.number(0);
        } else {
            self.number(if item.lock.value { 2 } else { 1 });
            self.stamp(item.lock.at);
            self.stamp(item.group.at);
            self.bytes(item.group.value.as_deref().unwrap_or_default().as_bytes());
        }
        match &item.body {
            Body::Ink(ink) => {
                self.number(if ink.mask.is_some() { 1 } else { 0 });
                self.stamp(ink.tool.at);
                self.out.push(ink.tool.value);
                self.stamp(ink.shape.at);
                self.bytes(ink.shape.value.page.as_bytes());
                self.float(ink.shape.value.width);
                self.out.push(ink.shape.value.cut);
                self.bytes(&ink.shape.value.points);
                if let Some(mask) = &ink.mask {
                    self.stamp(mask.at);
                    self.stamp(mask.value.on);
                    self.number(mask.value.chains.len() as u64);
                    for chain in &mask.value.chains {
                        self.number(chain.len() as u64);
                        chain.iter().for_each(|one| self.float(*one));
                    }
                }
            }
            Body::Text(text) => {
                self.number(2);
                let corner = &text.corner.value;
                self.stamp(text.corner.at);
                self.bytes(corner.page.as_bytes());
                put_signed(&mut self.out, corner.x);
                put_signed(&mut self.out, corner.y);
                self.stamp(text.size.at);
                put_signed(&mut self.out, text.size.value.0);
                put_signed(&mut self.out, text.size.value.1);
                self.stamp(text.font.at);
                self.float(text.font.value);
                self.stamp(text.spacing.at);
                self.number(text.spacing.value.is_some().into());
                text.spacing.value.iter().for_each(|one| self.float(*one));
                self.stamp(text.auto.at);
                self.number(text.auto.value.into());
                self.stamp(text.breaks.at);
                self.out.extend_from_slice(&text.breaks.value.of.to_le_bytes());
                self.numbers(&text.breaks.value.at);
                self.dots(&text.words.heads);
                self.bytes(&text.words.blob);
                self.bytes(text.words.plain.as_bytes());
                self.numbers(&text.words.bold);
            }
            Body::Thing(thing) => {
                self.number(4);
                let (corner, rest) = (&thing.corner.value, &thing.rest.value);
                self.stamp(thing.corner.at);
                self.bytes(corner.page.as_bytes());
                put_signed(&mut self.out, corner.x);
                put_signed(&mut self.out, corner.y);
                self.stamp(thing.rest.at);
                self.bytes(rest.tool.as_bytes());
                self.bytes(&rest.points);
                self.float(rest.width);
                self.bytes(rest.own.as_bytes());
            }
            Body::Page(page) => {
                self.number(3);
                self.stamp(page.at);
                self.bytes(page.value.after.as_bytes());
                self.float(page.value.width);
                self.float(page.value.height);
            }
        }
    }

    fn numbers(&mut self, list: &[u32]) {
        self.number(list.len() as u64);
        list.iter().for_each(|one| self.number((*one).into()));
    }

    pub fn changes(&mut self, changes: &Changes) {
        self.bytes(changes.board.as_bytes());
        self.have(&changes.from);
        self.have(&changes.to);
        self.float(changes.updated);
        self.number(changes.meta.is_some().into());
        if let Some(meta) = &changes.meta {
            self.meta(meta);
        }
        self.number(changes.items.len() as u64);
        changes.items.iter().for_each(|item| self.item(item));
    }

    /// `MAGIC | 后面全部的 crc32 | 原文长度 | deflate(号的表 + 内容)`。校验盖住压缩后的字节，坏一位也认得出
    pub fn finish(self, level: u32) -> Vec<u8> {
        let mut plain = Vec::with_capacity(self.out.len() + 16 * self.replicas.len());
        put(&mut plain, self.replicas.len() as u64);
        self.replicas.iter().for_each(|one| plain.extend_from_slice(&one.to_le_bytes()));
        plain.extend_from_slice(&self.out);
        let mut head = [&MAGIC[..], &[0; 4]].concat();
        put(&mut head, plain.len() as u64);
        let mut packer = DeflateEncoder::new(head, Compression::new(level));
        let mut out = packer.write_all(&plain).and_then(|()| packer.finish()).expect("写进内存不会失败");
        let sum = crc(&out[8..]);
        out[4..8].copy_from_slice(&sum.to_le_bytes());
        out
    }
}

pub fn crc(bytes: &[u8]) -> u32 {
    let mut crc = Crc::new();
    crc.update(bytes);
    crc.sum()
}

/// 解开并核对过的原文，交给 [`Reader`]。
pub fn unpack(blob: &[u8]) -> Result<Vec<u8>, String> {
    let rest = blob.strip_prefix(MAGIC).ok_or("不是白板的改动")?;
    let (sum, mut rest) = rest.split_first_chunk::<4>().ok_or("内容不完整")?;
    if crc(rest) != u32::from_le_bytes(*sum) {
        return Err("内容不完整".into());
    }
    let length = get(&mut rest).filter(|length| *length <= MAX_PLAIN).ok_or("内容不完整")?;
    let mut plain = Vec::new();
    DeflateDecoder::new(rest).take(length + 1).read_to_end(&mut plain).map_err(|exc| format!("内容不完整：{exc}"))?;
    if plain.len() as u64 != length {
        return Err("内容不完整".into());
    }
    Ok(plain)
}

pub struct Reader<'a> {
    data: &'a [u8],
    replicas: Vec<u64>,
    base: Stamp,
}

impl<'a> Reader<'a> {
    pub fn new(plain: &'a [u8]) -> Option<Self> {
        let mut reader = Reader { data: plain, replicas: Vec::new(), base: Stamp::default() };
        let count = reader.count(8)?;
        for _ in 0..count {
            let replica = u64::from_le_bytes(*reader.array()?);
            reader.replicas.push(replica);
        }
        Some(reader)
    }

    pub fn number(&mut self) -> Option<u64> {
        get(&mut self.data)
    }

    /// 后面有这么多样，每样至少 `size` 字节：对不上就是坏的，不按它去要内存。
    pub fn count(&mut self, size: usize) -> Option<usize> {
        let count = usize::try_from(self.number()?).ok()?;
        (count.checked_mul(size)? <= self.data.len()).then_some(count)
    }

    fn array<const N: usize>(&mut self) -> Option<&'a [u8; N]> {
        let (head, rest) = self.data.split_first_chunk()?;
        self.data = rest;
        Some(head)
    }

    pub fn bytes(&mut self) -> Option<&'a [u8]> {
        let count = self.count(1)?;
        let (head, rest) = self.data.split_at(count);
        self.data = rest;
        Some(head)
    }

    pub fn text(&mut self) -> Option<&'a str> {
        std::str::from_utf8(self.bytes()?).ok()
    }

    fn float(&mut self) -> Option<Num> {
        Some(f64::from_le_bytes(*self.array()?)).filter(|one| one.is_finite()).map(Num)
    }

    fn byte(&mut self) -> Option<u8> {
        self.array::<1>().map(|one| one[0])
    }

    fn stamp(&mut self) -> Option<Stamp> {
        let code = self.number()?;
        if code == 0 {
            return Some(self.base);
        }
        let replica = *self.replicas.get(usize::try_from(code - 1).ok()?)?;
        let time = self.base.time.checked_add_signed(get_signed(&mut self.data)?)?;
        (time < MAX_TIME).then_some(Stamp { time, replica })
    }

    pub fn dots(&mut self) -> Option<Dots> {
        let mut dots = Dots::default();
        for _ in 0..self.count(1)? {
            dots.raise(self.stamp()?);
        }
        Some(dots)
    }

    pub fn have(&mut self) -> Option<Have> {
        let upto = self.dots()?;
        let loose = (0..self.count(3)?).map(|_| Some((self.text()?.into(), self.stamp()?))).collect::<Option<_>>()?;
        Some(Have { upto, loose })
    }

    fn numbers(&mut self) -> Option<Vec<u32>> {
        (0..self.count(1)?).map(|_| u32::try_from(self.number()?).ok()).collect()
    }

    fn meta(&mut self) -> Option<Meta> {
        let made = self.stamp()?;
        self.base = made;
        let (created, updated) = (Reg::new(made, self.float()?), Num(0.0));
        let (log, seen) = (self.dots()?, self.have()?);
        let mut parts = BTreeMap::new();
        for _ in 0..self.count(3)? {
            parts.insert(self.text()?.into(), Reg::new(self.stamp()?, self.text()?.into()));
        }
        let mut data = BTreeMap::new();
        for _ in 0..self.count(4)? {
            let (key, at, present, value) = (self.text()?, self.stamp()?, self.number()? == 1, self.text()?);
            data.insert(key.into(), Reg::new(at, present.then(|| value.into())));
        }
        Some(Meta { log, seen, created, updated, parts, data })
    }

    fn item(&mut self) -> Option<Item> {
        let id = self.text()?.into();
        let made = self.stamp()?;
        self.base = made;
        let n = Reg::new(made, get_signed(&mut self.data)?);
        let (log, edits, seen) = (self.dots()?, self.dots()?, self.dots()?);
        let dev = Reg::new(self.stamp()?, self.text()?.into());
        let color = Reg::new(self.stamp()?, *self.array()?);
        std::str::from_utf8(&color.value).ok()?;
        let (lock, group) = match self.number()? {
            0 => (Reg::new(made, false), Reg::new(made, None)),
            locked @ 1..=2 => {
                let lock = Reg::new(self.stamp()?, locked == 2);
                let (at, group) = (self.stamp()?, self.text()?);
                (group.is_empty() || is_id(group)).then_some(())?;
                (lock, Reg::new(at, (!group.is_empty()).then(|| group.into())))
            }
            _ => return None,
        };
        let body = match self.number()? {
            2 => Body::Text(Box::new(self.text_box()?)),
            3 => {
                let (at, after) = (self.stamp()?, self.text()?.into());
                Body::Page(Reg::new(at, PageBody { after, width: self.float()?, height: self.float()? }))
            }
            4 => {
                let (corner, at) = (self.corner()?, self.stamp()?);
                let (tool, points, width, own) = (self.text()?.into(), self.bytes()?, self.float()?, self.text()?);
                decode(points)?;
                serde_json::from_str::<serde_json::Map<String, serde_json::Value>>(own).ok()?;
                let rest = Rest { tool, points: points.into(), width, own: own.into() };
                Body::Thing(Box::new(Thing { corner, rest: Reg::new(at, rest) }))
            }
            masked @ 0..=1 => Body::Ink(self.ink(masked == 1)?),
            _ => return None,
        };
        Some(Item { id, log, edits, seen, n, dev, color, group, lock, body })
    }

    fn ink(&mut self, masked: bool) -> Option<Ink> {
        let tool = Reg::new(self.stamp()?, self.byte()?);
        let at = self.stamp()?;
        let page = self.text()?.into();
        let (width, cut, points) = (self.float()?, self.byte()?, self.bytes()?);
        decode(points)?;
        let shape = Reg::new(at, Shape { page, points: points.into(), width, cut });
        let mut ink = Ink { tool, shape, mask: None };
        if masked {
            let (at, on) = (self.stamp()?, self.stamp()?);
            let chains = (0..self.count(1)?).map(|_| (0..self.count(8)?).map(|_| self.float()).collect());
            ink.mask = Some(Box::new(Reg::new(at, Mask { on, chains: chains.collect::<Option<_>>()? })));
        }
        Some(ink)
    }

    fn corner(&mut self) -> Option<Reg<Corner>> {
        let (at, page) = (self.stamp()?, self.text()?.into());
        Some(Reg::new(at, Corner { page, x: get_signed(&mut self.data)?, y: get_signed(&mut self.data)? }))
    }

    fn pair(&mut self) -> Option<Reg<(i64, i64)>> {
        Some(Reg::new(self.stamp()?, (get_signed(&mut self.data)?, get_signed(&mut self.data)?)))
    }

    fn text_box(&mut self) -> Option<TextBox> {
        Some(TextBox {
            corner: self.corner()?,
            size: self.pair()?,
            font: Reg::new(self.stamp()?, self.float()?),
            spacing: Reg::new(self.stamp()?, if self.number()? == 1 { Some(self.float()?) } else { None }),
            auto: Reg::new(self.stamp()?, self.number()? == 1),
            breaks: Reg::new(self.stamp()?, Breaks { of: u64::from_le_bytes(*self.array()?), at: self.numbers()? }),
            words: Words {
                heads: self.dots()?,
                blob: self.bytes()?.into(),
                plain: self.text()?.into(),
                bold: self.numbers()?.into(),
            },
        })
    }

    pub fn changes(&mut self) -> Option<Changes> {
        let board = self.text()?.into();
        let (from, to) = (self.have()?, self.have()?);
        let updated = self.float()?;
        let mut meta = if self.number()? == 1 { Some(self.meta()?) } else { None };
        meta.iter_mut().for_each(|meta: &mut Meta| meta.updated = updated);
        let items = (0..self.count(8)?).map(|_| self.item().map(Arc::new)).collect::<Option<_>>()?;
        self.data.is_empty().then_some(Changes { board, from, to, updated, meta, items })
    }
}

impl Changes {
    /// 对方什么都不缺。
    pub fn is_empty(&self) -> bool {
        self.items.is_empty() && self.meta.is_none()
    }

    pub fn pack(&self) -> Vec<u8> {
        let mut writer = Writer::default();
        writer.changes(self);
        writer.finish(1)
    }

    /// 别的设备送来的。从头核对：文字的历史和随它送来的纯文字对得上才收。
    pub fn unpack(blob: &[u8]) -> Result<Changes, String> {
        let plain = unpack(blob)?;
        let changes = Reader::new(&plain).and_then(|mut reader| reader.changes()).ok_or("内容不合法")?;
        let sound = |item: &Arc<Item>| !matches!(&item.body, Body::Text(text) if !text.words.is_sound());
        changes.items.iter().all(sound).then_some(changes).ok_or_else(|| "文字的历史不合法".into())
    }
}
