//! 一块白板存成一个文件：开头一段是整块，之后每次存盘只在后面接一段动过的。
//!
//! ```text
//! WBK1 | 版本 | 段 | 段 | …
//! 段 = WBP1 | 头的长度 u32 | 内容的长度 u32 | 前两样和头的 crc32 | 头（JSON，列白板时只读它） | 内容（wire.rs）
//! ```
//!
//! 断电时最后一段可能只写了一半：后面再没有完整的段，就是这种情况，丢掉它，前面的照常打开。
//! 坏的后面还有完整的段，就不是没写完，是文件坏了：整块锁住，不改也不写。

use std::fs::{self, File, OpenOptions};
use std::io::{self, Cursor, Read, Seek, SeekFrom, Write};
use std::path::Path;

use serde_json::{json, Value};

use crate::board::{Board, Cids, Segment};
use crate::clock::Have;
use crate::wire::{crc, unpack, Reader, Writer};

const MAGIC: &[u8; 4] = b"WBK1";
const VERSION: u8 = 1;
const MARK: &[u8; 4] = b"WBP1";
const START: u64 = 5;
/// 段里头之前的部分
const LEAD: usize = 16;
/// 接在后面的比开头那段还多（至少这么多）时，下次整块重写
const ROOM: u64 = 256 * 1024;

/// 盘上那个文件现在的样子，下次从它后面接着写。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Place {
    pub length: u64,
    /// 到这里为止是开头那段
    base: u64,
}

impl Place {
    pub fn is_full(self) -> bool {
        self.length - self.base > self.base.max(ROOM)
    }
}

fn corrupt(detail: &str) -> Value {
    json!({"reason": "corrupt", "detail": detail})
}

pub fn unreadable(exc: &io::Error) -> Value {
    json!({"reason": "unreadable", "detail": exc.kind().to_string()})
}

fn seal(head: &Value, body: &[u8]) -> Vec<u8> {
    let head = head.to_string();
    let size = |length: usize| u32::try_from(length).expect("一段不到 4 GB").to_le_bytes();
    let covered = [&size(head.len())[..], &size(body.len()), head.as_bytes()].concat();
    let (lengths, head) = covered.split_at(8);
    [MARK, lengths, &crc(&covered).to_le_bytes(), head, body].concat()
}

fn pack<'a>(cids: impl ExactSizeIterator<Item = &'a Box<str>>, write: impl FnOnce(&mut Writer), level: u32) -> Vec<u8> {
    let mut writer = Writer::default();
    writer.number(cids.len() as u64);
    cids.for_each(|cid| writer.bytes(cid.as_bytes()));
    write(&mut writer);
    writer.finish(level)
}

/// 整块写成一个文件。
pub fn whole(board: &Board) -> (Vec<u8>, Place) {
    let head = json!({"meta": board.shown_meta(), "alive": board.alive(), "have": board.have().json()});
    let body = pack(board.cids.iter(), |writer| writer.changes(&board.changes(&Default::default())), 6);
    let blob = [&MAGIC[..], &[VERSION], &seal(&head, &body)].concat();
    let length = blob.len() as u64;
    (blob, Place { length, base: length })
}

/// 动过的写成一段，接在文件后面。
pub fn part(segment: &Segment) -> Vec<u8> {
    let changes = &segment.changes;
    let mut head = json!({"alive": segment.alive, "updated": changes.updated.0, "have": changes.to.json()});
    if let Some(meta) = &segment.meta {
        head["meta"] = meta.clone();
    }
    seal(&head, &pack(segment.cids.iter(), |writer| writer.changes(changes), 6))
}

struct Part {
    head: Value,
    body: Vec<u8>,
    end: u64,
}

/// 从 `at` 读一段。`Ok(None)`：这里没有完整的一段。`body` 是假时跳过内容，也不核对它。
fn read_part(file: &mut (impl Read + Seek), at: u64, length: u64, body: bool) -> io::Result<Option<Part>> {
    let mut lead = [0; LEAD];
    if at + LEAD as u64 > length {
        return Ok(None);
    }
    file.seek(SeekFrom::Start(at))?;
    file.read_exact(&mut lead)?;
    let number = |from: usize| u32::from_le_bytes(lead[from..from + 4].try_into().expect("四个字节"));
    let (head_size, body_size, sum) = (number(4), number(8), number(12));
    let end = at + LEAD as u64 + u64::from(head_size) + u64::from(body_size);
    if !lead.starts_with(MARK) || end > length {
        return Ok(None);
    }
    let mut covered = lead[4..12].to_vec();
    file.take(head_size.into()).read_to_end(&mut covered)?;
    if crc(&covered) != sum {
        return Ok(None);
    }
    let Ok(head) = serde_json::from_slice(&covered[8..]) else { return Ok(None) };
    let mut packed = Vec::new();
    if body {
        file.take(body_size.into()).read_to_end(&mut packed)?;
        let Ok(plain) = unpack(&packed) else { return Ok(None) };
        packed = plain;
    }
    Ok(Some(Part { head, body: packed, end }))
}

/// 一段一段交给 `each`，返回读到哪里、开头那段到哪里。后面没写完的一段不算错。
fn walk(
    file: &mut (impl Read + Seek),
    body: bool,
    mut each: impl FnMut(Part) -> Option<()>,
) -> Result<(Place, u64), Value> {
    let failed = |exc: io::Error| unreadable(&exc);
    let length = file.seek(SeekFrom::End(0)).map_err(failed)?;
    let mut start = [0; START as usize];
    if length < START {
        return Err(corrupt("文件头不完整"));
    }
    file.rewind().and_then(|()| file.read_exact(&mut start)).map_err(failed)?;
    let version = start[4];
    if !start.starts_with(MAGIC) || version == 0 {
        return Err(corrupt("不是白板文件"));
    }
    if version > VERSION {
        return Err(json!({"reason": "newer", "version": version}));
    }
    let mut place = Place { length: START, base: START };
    while place.length < length {
        let Some(part) = read_part(file, place.length, length, body).map_err(failed)? else {
            if place.length == START {
                return Err(corrupt("内容不完整"));
            }
            if any_part(file, place.length + 1, length).map_err(failed)? {
                return Err(corrupt("中间有一段坏了"));
            }
            break;
        };
        let end = part.end;
        each(part).ok_or_else(|| corrupt("内容不合法"))?;
        if place.base == START {
            place.base = end;
        }
        place.length = end;
    }
    if place.length == START {
        return Err(corrupt("内容不完整"));
    }
    Ok((place, length))
}

/// 从 `at` 往后还有没有完整的一段。
fn any_part(file: &mut (impl Read + Seek), at: u64, length: u64) -> io::Result<bool> {
    let mut rest = Vec::new();
    file.seek(SeekFrom::Start(at))?;
    file.read_to_end(&mut rest)?;
    for (offset, _) in rest.windows(MARK.len()).enumerate().filter(|(_, four)| four == MARK) {
        if read_part(file, at + offset as u64, length, false)?.is_some() {
            return Ok(true);
        }
    }
    Ok(false)
}

/// 没打开的白板，列出来和同步时要的。
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Listing {
    pub meta: Value,
    /// 假的是删掉的
    pub alive: bool,
    /// 有了哪些改动
    pub have: Have,
}

/// 只读每一段的头。
pub fn listing(file: &mut (impl Read + Seek)) -> Result<Listing, Value> {
    let mut out = Listing::default();
    walk(file, false, |mut part| {
        out.alive = part.head["alive"].as_bool()?;
        out.have.join(&Have::parse(&part.head["have"])?);
        if part.head["meta"].is_object() {
            out.meta = part.head["meta"].take();
        } else {
            out.meta.as_object_mut()?.insert("updated".into(), part.head["updated"].take());
        }
        Some(())
    })?;
    Ok(out)
}

/// 读出整块。第二个是接着写的地方；末尾有没写完的一段时是 `None`，下次整块重写。
pub fn read(blob: &[u8], epoch: String) -> Result<(Board, Option<Place>), Value> {
    let mut board: Option<Board> = None;
    let (place, length) = walk(&mut Cursor::new(blob), true, |part| {
        let mut reader = Reader::new(&part.body)?;
        let cids = (0..reader.count(1)?).map(|_| reader.text()).collect::<Option<Vec<_>>>()?;
        let mut kept = Cids::default();
        match &mut board {
            None => {
                cids.into_iter().for_each(|cid| kept.add(cid));
                board = Some(Board::load(reader.changes()?, kept, epoch.clone())?);
            }
            Some(board) => {
                cids.into_iter().for_each(|cid| board.cids.add(cid));
                board.replay(reader.changes()?)?;
            }
        }
        Some(())
    })?;
    let board = board.ok_or_else(|| corrupt("内容不完整"))?;
    if place.length < length {
        eprintln!("disk::read：{} 末尾有 {} 字节没写完，不要了", board.id, length - place.length);
    }
    Ok((board, (place.length == length).then_some(place)))
}

/// 先写临时文件再换上去：断电时盘上不是旧的就是新的，写不下时不留半截。
pub fn write_whole(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let aside = path.with_extension("tmp");
    let write = || {
        let mut file = File::create(&aside)?;
        file.write_all(bytes)?;
        file.sync_all()?;
        fs::rename(&aside, path)?;
        // 目录也要落盘，不然断电后可能还是旧的名字
        path.parent().map_or(Ok(()), |dir| File::open(dir)?.sync_all())
    };
    write().inspect_err(|_| {
        if let Err(exc) = fs::remove_file(&aside) {
            if exc.kind() != io::ErrorKind::NotFound {
                eprintln!("write_whole：删不掉写了一半的 {}：{exc}", aside.display());
            }
        }
    })
}

/// 接在后面。文件不是上次写完的样子（别的程序动过）时不接，调用方整块重写。
pub fn append(path: &Path, place: Place, bytes: &[u8]) -> io::Result<Place> {
    let mut file = OpenOptions::new().append(true).open(path)?;
    if file.metadata()?.len() != place.length {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "文件被别的程序改过"));
    }
    if let Err(exc) = file.write_all(bytes).and_then(|()| file.sync_all()) {
        // 收不回去也不要紧：读的时候认得出没写完的一段
        if let Err(exc) = file.set_len(place.length) {
            eprintln!("append：收不回写了一半的 {}：{exc}", path.display());
        }
        return Err(exc);
    }
    Ok(Place { length: place.length + bytes.len() as u64, ..place })
}
