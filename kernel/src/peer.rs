//! 和一台配对的 Mac 同步。Mac 那边不换内核（docs/backlog/041-ipad-offline.md 第 5 步），合并全在这一边做。
//!
//! 每台 Mac 在这里另存一份「它上次的样子」（底稿）。一块白板同步一次是这样：
//!
//! 1. 要它现在的文件，和底稿比，差别就是 Mac 上改了什么（[`Board::absorb`]）；
//! 2. 底稿合进自己的白板库，规则和两台内核之间一样；
//! 3. 自己有、底稿没有的，在底稿的复印件上合一遍，差别就是 Mac 要做的（[`Board::steps_to`]）；
//! 4. 发给它。它整批做完、存进文件才回答，之后复印件就是新的底稿。
//!
//! 不丢、不重复靠这几条：
//! - Mac 只回答已经存进文件的内容，底稿里就不会有它断电以后又没有了的；
//! - 批号和内容一起存在 Mac 的文件里，整块发过去的也一样。发出前把这一批先存下来，没收到回答时，下次看文件里
//!   有没有批号；
//! - Mac 的文件记着自己接着哪几版改的。认不出是接着底稿改的（恢复了备份），少了的就不当成删掉；
//! - 底稿或者记录没有了、坏了，拿自己的和它比，两边有的都留着；
//! - 白板整块不见了，只有 Mac 说是它彻底删除的才算，不然重新发过去；
//! - Mac 的文件从这边看过以后又变了，这一批它不做，从头再来。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::board::foreign::Since;
use crate::board::Board;
use crate::clock::{Clock, Have};
use crate::disk;
use crate::host::is_picture;
use crate::kernel::{is_board_id, new_id, random, read_file, Kernel, Now};
use crate::meta::Meta;
use crate::wbz;
use crate::wire::Changes;

/// Mac 的文件最多记这么多版（storage.py 的 MAX_MARKS）：满了的话，更早的可能是挤掉的
const MARKS_KEPT_THERE: usize = 1000;
/// 这边记住它最近的几版
const MARKS_KEPT: usize = 30;
/// 它一直在写、一批总是做不了时，这一轮试几次
const TRIES: usize = 3;
/// 每批告诉它这边最近收过的几个操作编号：网页只会把半分钟之内的再发一遍
const CIDS_SENT: usize = 1000;

/// 发给 Mac 的一个请求。
pub struct Request {
    pub method: &'static str,
    pub path: String,
    pub body: Vec<u8>,
}

/// 它的回答。连不上时 `status` 是 0。
pub struct Answer {
    pub status: u16,
    pub body: Vec<u8>,
}

/// 发请求、等回答，由外壳做。
pub type Ask<'a> = &'a dyn Fn(Request) -> Answer;

/// 两边各做了一遍的文字框：编号，都没做之前的字，它那边现在的字。
pub type Twice = (Box<str>, Arc<str>, Arc<str>);

/// 合进自己的白板库（[`Kernel::join_once`]）
pub type Join<'a> = &'a dyn Fn(&Changes, &[Twice]) -> Result<(), String>;

/// 同步要用到的自己这一边。
pub struct Own<'a> {
    pub kernel: &'a Kernel,
    /// 放原件和图片的目录
    pub docs: &'a Path,
    pub join: Join<'a>,
    /// 这块白板收过这几个操作编号
    pub cover: &'a dyn Fn(&str, &[&str]),
}

/// 要一个文件的结果。
#[derive(PartialEq)]
enum Got {
    New,
    Already,
    NotThere,
}

/// 一块白板上次同步到哪里。
#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default)]
struct Note {
    /// 发出去的批号里写的「谁」：Mac 每个只留最后一批（storage.py 的 BATCH_RE）
    who: String,
    /// 底稿是它的哪一份文件
    stamp: String,
    /// 那份文件最近的几个版本编号，旧的在前
    marks: Vec<String>,
    /// 底稿有哪些改动（[`Have::json`]）
    have: Value,
    alive: bool,
    /// 发出去、还没收到回答的一批
    sent: Option<String>,
    /// 这边还没有的原件和图片：`doc-<白板编号>`、图片的名字
    wants: BTreeSet<String>,
}

/// 一轮的结果。
#[derive(Debug, Default, PartialEq)]
pub struct Round {
    /// 同步了几块
    pub done: usize,
    /// 收下了几个原件和图片
    pub files: usize,
    /// 还缺几个，Mac 上暂时也没有的也算。只同步白板的那种轮也数：外壳照它接着去要
    pub left: usize,
    /// 没同步成的和原因，下一轮再试
    pub failed: BTreeMap<Box<str>, String>,
    /// 其中自己这边写了、它还没有的：页面先别换到它那边，不然刚写的看不到
    pub held: Vec<Box<str>>,
}

/// 它的一份文件：头一行是说明，后面是 .wbz。
#[derive(Deserialize)]
struct Head {
    stamp: String,
    marks: Vec<String>,
    /// 收下的操作编号
    cids: BTreeSet<String>,
}

#[derive(Deserialize)]
struct Listing {
    /// 它的白板库的编号，换了存储目录就是另一个
    library: String,
    /// 编号到「哪一份文件」
    boards: BTreeMap<Box<str>, String>,
    /// 它彻底删除过的
    purged: BTreeSet<Box<str>>,
}

pub struct Peer {
    /// 每个白板库在里面各有一个目录
    root: PathBuf,
    /// 现在是哪个白板库。还没问过是空的
    library: Mutex<String>,
    now: Now,
    /// 读 Mac 的改动时盖的号。一次打开换一个
    replica: u64,
    /// 一次只有一轮
    busy: Mutex<()>,
    seen: AtomicUsize,
    total: AtomicUsize,
}

/// 连不上、它说不行：这一轮到此为止，不是哪一块的问题。
struct Offline(String);

enum Trouble {
    Offline(Offline),
    Board(String),
}

impl From<String> for Trouble {
    fn from(why: String) -> Self {
        Trouble::Board(why)
    }
}

impl From<&str> for Trouble {
    fn from(why: &str) -> Self {
        Trouble::Board(why.into())
    }
}

fn why(status: u16) -> Trouble {
    match status {
        0 => Trouble::Offline(Offline("连不上".into())),
        401 | 403 => Trouble::Offline(Offline("配对已经移除".into())),
        423 => Trouble::Board("这块白板在 Mac 上读不全".into()),
        507 => Trouble::Board("Mac 上存不下了".into()),
        other => Trouble::Board(format!("Mac 回答 {other}")),
    }
}

impl Peer {
    /// `root` 是放同步记录的目录。
    pub fn open(root: &Path, now: Now) -> Result<Peer, String> {
        fs::create_dir_all(root).map_err(|exc| format!("建不了同步的目录：{exc}"))?;
        let (seen, total) = (AtomicUsize::new(0), AtomicUsize::new(0));
        let library = Mutex::default();
        Ok(Peer { root: root.into(), library, now, replica: random(2), busy: Mutex::new(()), seen, total })
    }

    fn path(&self, id: &str, what: &str) -> PathBuf {
        self.place().join(format!("{id}.{what}"))
    }

    fn place(&self) -> PathBuf {
        self.root.join(&*self.library.lock().unwrap_or_else(|poisoned| poisoned.into_inner()))
    }

    /// 坏了的挪开，当成没有：从自己的重新比一遍，两边的都会在。
    fn put_aside(&self, id: &str, what: &str, why: &str) -> Result<(), String> {
        let path = self.path(id, what);
        eprintln!("Peer::put_aside：{} 读不出来，重新来过：{why}", path.display());
        fs::rename(&path, path.with_extension(format!("{what}.bad"))).map_err(|exc| format!("坏了的记录挪不开：{exc}"))
    }

    fn note(&self, id: &str) -> Result<Note, String> {
        match fs::read(self.path(id, "json")) {
            Ok(text) => match serde_json::from_slice(&text) {
                Ok(note) => Ok(note),
                Err(exc) => self.put_aside(id, "json", &exc.to_string()).map(|()| Note::default()),
            },
            Err(exc) if exc.kind() == ErrorKind::NotFound => Ok(Note::default()),
            Err(exc) => Err(format!("同步记录读不出来：{exc}")),
        }
    }

    fn write(&self, id: &str, what: &str, bytes: &[u8]) -> Result<(), String> {
        disk::write_whole(&self.path(id, what), bytes).map_err(|exc| format!("存不下同步记录：{exc}"))
    }

    fn write_note(&self, id: &str, note: &Note) -> Result<(), String> {
        self.write(id, "json", &serde_json::to_vec(note).expect("都是能写成 JSON 的值"))
    }

    /// 底稿。没有同步过返回 None。
    fn draft(&self, id: &str) -> Result<Option<Board>, String> {
        let path = self.path(id, "wbk");
        if !path.exists() {
            return Ok(None);
        }
        match read_file(&path) {
            Ok((board, _)) => Ok(Some(board)),
            Err(why) => self.put_aside(id, "wbk", &why.to_string()).map(|()| None),
        }
    }

    fn write_draft(&self, board: &Board) -> Result<(), String> {
        self.write(&board.id, "wbk", &disk::whole(board).0)
    }

    /// 同步一轮：两边都没有变过的不看。原件和图片另外要（[`Peer::files`]）。
    pub fn sync(&self, own: &Own, ask: Ask) -> Result<Round, String> {
        let _busy = self.busy.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let answer = ask(Request { method: "GET", path: "/api/sync".into(), body: Vec::new() });
        if answer.status != 200 {
            return Err(match why(answer.status) {
                Trouble::Offline(Offline(why)) | Trouble::Board(why) => why,
            });
        }
        let listing: Listing =
            serde_json::from_slice(&answer.body).map_err(|exc| format!("Mac 的回答看不懂：{exc}"))?;
        if !is_board_id(&listing.library) {
            return Err("Mac 的回答看不懂：没有白板库的编号".into());
        }
        fs::create_dir_all(self.root.join(&listing.library)).map_err(|exc| format!("建不了同步的目录：{exc}"))?;
        *self.library.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) = listing.library.clone();
        let haves = own.kernel.haves();
        let mut ids: BTreeSet<Box<str>> = listing.boards.keys().chain(haves.keys()).cloned().collect();
        ids.extend(self.known()?);
        let mut round = Round::default();
        ids.retain(|id| is_board_id(id));
        self.total.store(ids.len(), Ordering::Relaxed);
        for (seen, id) in ids.into_iter().enumerate() {
            self.seen.store(seen, Ordering::Relaxed);
            let theirs = listing.boards.get(&id).map(String::as_str);
            let done = self.note(&id).map_err(Trouble::from).and_then(|note| {
                if self.settled(&note, theirs, haves.get(&id)) {
                    return Ok(false);
                }
                self.board(own, &id, note, theirs.is_some(), listing.purged.contains(&id), ask).map(|()| true)
            });
            match done {
                Ok(done) => round.done += usize::from(done),
                Err(Trouble::Board(why)) => {
                    eprintln!("Peer::sync：白板 {id} 没有同步成：{why}");
                    // 记录读不出来的，当成它没有
                    let there = self.note(&id).ok().and_then(|note| Have::parse(&note.have)).unwrap_or_default();
                    if own.kernel.haves().get(&id).is_some_and(|here| !there.includes(here)) {
                        round.held.push(id.clone());
                    }
                    round.failed.insert(id, why);
                }
                Err(Trouble::Offline(Offline(why))) => return Err(why),
            }
        }
        for id in self.known()? {
            // 记录读不出来的，上面已经算没有同步成
            round.left += self.note(&id).map_or(0, |note| note.wants.len());
        }
        Ok(round)
    }

    /// 要这边缺的原件和图片，最多 `most` 个。要的时候不占着 `busy`：一份几十 MB 的 PDF 传着，写的字照样能同步。
    pub fn files(&self, own: &Own, most: usize, ask: Ask) -> Result<Round, String> {
        let mut round = Round::default();
        if self.library.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).is_empty() {
            return Ok(round); // 还没同步过一轮，不知道缺什么
        }
        for id in self.known()? {
            for name in self.with_note(&id, |note| note.wants.clone())? {
                if round.files >= most {
                    round.left += 1;
                    continue;
                }
                match self.fetch(own.docs, &name, ask) {
                    // 它可能只是暂时没有（外置盘没接上、从备份里还没放回来）：留着，以后再问
                    Ok(Got::NotThere) => {
                        round.left += 1;
                        continue;
                    }
                    Ok(got) => round.files += usize::from(got == Got::New),
                    Err(Trouble::Offline(Offline(why))) => return Err(why),
                    Err(Trouble::Board(why)) => {
                        eprintln!("Peer::files：白板 {id} 的文件 {name} 没有收到：{why}");
                        round.failed.insert(id.clone(), why);
                        round.left += 1;
                        continue;
                    }
                }
                self.with_note(&id, |note| note.wants.remove(&name))?;
            }
        }
        Ok(round)
    }

    /// 同步过的白板。
    fn known(&self) -> Result<BTreeSet<Box<str>>, String> {
        let entries = fs::read_dir(self.place()).map_err(|exc| format!("同步的目录读不出来：{exc}"))?;
        let names = entries.flatten().filter_map(|entry| entry.file_name().into_string().ok());
        Ok(names.filter_map(|name| name.strip_suffix(".json").filter(|id| is_board_id(id)).map(Box::from)).collect())
    }

    /// 看一眼、改一下这块的记录，改了才存。
    fn with_note<T>(&self, id: &str, change: impl FnOnce(&mut Note) -> T) -> Result<T, String> {
        let _busy = self.busy.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let mut note = self.note(id)?;
        let before = note.wants.len();
        let out = change(&mut note);
        if note.wants.len() != before {
            self.write_note(id, &note)?;
        }
        Ok(out)
    }

    /// 这一轮看过几块、一共几块。别的线程随时可以问。
    pub fn progress(&self) -> (usize, usize) {
        (self.seen.load(Ordering::Relaxed), self.total.load(Ordering::Relaxed))
    }

    /// 要一个原件或者图片。已经有了的不要。
    fn fetch(&self, docs: &Path, name: &str, ask: Ask) -> Result<Got, Trouble> {
        if on_disk(docs, name).is_some() {
            return Ok(Got::Already);
        }
        let answer = ask(Request { method: "GET", path: format!("/api/sync/file/{name}"), body: Vec::new() });
        if answer.status == 404 {
            return Ok(Got::NotThere);
        }
        if answer.status != 200 {
            return Err(why(answer.status));
        }
        #[derive(Deserialize)]
        struct Head {
            ext: String,
            size: usize,
        }
        let (head, body): (Head, _) = framed(&answer.body)?;
        if body.len() != head.size {
            return Err("没有收全".into());
        }
        let good = head.ext.starts_with('.') && head.ext.bytes().skip(1).all(|one| one.is_ascii_alphanumeric());
        let file = file_name(name).filter(|_| good).ok_or("文件名不合法")?;
        let path = docs.join(file + &head.ext);
        disk::write_whole(&path, body).map_err(|exc| Trouble::Board(format!("存不下：{exc}")))?;
        Ok(Got::New)
    }

    /// 发一批；Mac 说缺哪些文件，就先把文件送过去再发。这边也没有的，告诉它缺着也收。
    fn send(&self, docs: &Path, method: &'static str, id: &str, body: &[u8], ask: Ask) -> Result<Answer, Trouble> {
        let path = format!("/api/sync/{id}");
        let answer = ask(Request { method, path: path.clone(), body: body.into() });
        if answer.status != 424 {
            return Ok(answer);
        }
        let asked: Value = serde_json::from_slice(&answer.body).unwrap_or_default();
        let mut without = Vec::new();
        for name in asked["missing"].as_array().into_iter().flatten().filter_map(Value::as_str) {
            let Some(found) = on_disk(docs, name) else {
                eprintln!("Peer::send：白板 {id} 用到的 {name} 两边都没有，别的照发");
                without.push(name);
                continue;
            };
            let ext = found.extension().and_then(|ext| ext.to_str()).unwrap_or_default().to_lowercase();
            let body = fs::read(&found).map_err(|exc| format!("{name} 读不出来：{exc}"))?;
            let put = ask(Request { method: "PUT", path: format!("/api/sync/file/{name}?ext=.{ext}"), body });
            if put.status != 200 {
                return Err(why(put.status));
            }
        }
        let path = if without.is_empty() { path } else { format!("{path}?without={}", without.join(",")) };
        Ok(ask(Request { method, path, body: body.into() }))
    }

    /// 新的一批的编号。发之前先记下来。
    fn batch(&self, note: &mut Note) -> String {
        if note.who.is_empty() {
            note.who = new_id();
        }
        let cid = format!("sync.{}.{}", note.who, new_id());
        note.sent = Some(cid.clone());
        cid
    }

    /// 这块白板用到、这边还没有的文件。
    fn wants(&self, docs: &Path, board: &Board) -> BTreeSet<String> {
        let doc = board.shown_meta()["data"]["doc"].is_object().then(|| format!("doc-{}", board.id));
        doc.into_iter().chain(board.pictures()).filter(|name| on_disk(docs, name).is_none()).collect()
    }

    /// 上次同步之后两边都没有变过。
    fn settled(&self, note: &Note, theirs: Option<&str>, own: Option<&Have>) -> bool {
        let known = Have::parse(&note.have).unwrap_or_default();
        let there = match theirs {
            Some(stamp) => note.stamp == stamp,
            None => !note.alive,
        };
        // 自己这边也要有底稿里的全部：上次合进来的可能还没存盘就断电了
        let here = own.map_or(!note.alive, |own| known.includes(own) && own.includes(&known));
        there && here && note.sent.is_none()
    }

    fn board(&self, own: &Own, id: &str, mut note: Note, there: bool, purged: bool, ask: Ask) -> Result<(), Trouble> {
        let mut draft = self.draft(id)?;
        if draft.is_none() && !note.have.is_null() {
            eprintln!("Peer::board：白板 {id} 的底稿没有了，拿自己的和 Mac 上的比");
            note.sent = None;
        } else if draft.is_some() && note.have.is_null() {
            eprintln!("Peer::board：白板 {id} 的同步记录没有了，拿自己的和 Mac 上的比");
            draft = None;
        }
        if !there {
            if let Some(draft) = draft.as_mut().filter(|draft| draft.alive()) {
                if purged {
                    let mut clock = Clock::new(self.replica);
                    clock.observe(draft.latest());
                    draft.delete(&mut clock, (self.now)());
                } else {
                    eprintln!("Peer::board：Mac 上没有白板 {id} 了，也不是它删的，重新发过去");
                }
            }
            // 版本编号留着：发过去之前它又有了的话，靠它看出那份是不是更早的
            (note.stamp, note.sent) = (String::new(), None);
            return self.fresh(own, id, note, draft, ask);
        }
        for _ in 0..TRIES {
            let answer = ask(Request { method: "GET", path: format!("/api/sync/{id}"), body: Vec::new() });
            if answer.status != 200 {
                return Err(why(answer.status));
            }
            let (head, file): (Head, _) = framed(&answer.body)?;

            // 上次的一批没收到回答，里面有批号就是做了：这一份接着它改的
            let took = note.sent.take().is_some_and(|cid| head.cids.contains(&cid));
            if took {
                draft = Some(self.with_sent(id, draft)?);
            }
            let mut since = if took || follows(&note.marks, &head.marks) { Since::This } else { Since::Another };
            if draft.is_none() {
                // 没有底稿，自己却有：别的 iPad 送去的，或者底稿没了
                draft = self.own(own, id)?;
                since = Since::Unknown;
            }
            // `there` 是它现在有的，`board` 是新的底稿：只有它换成了别的一份时，两个才不一样
            let (mut before, mut again) = (HashMap::new(), false);
            let (mut board, there) = match draft.take() {
                Some(mut board) => {
                    let opened = wbz::open(file)?;
                    // 网页换一边连时，会把刚发过的几步再发一遍：两边都有的编号，就是各做了一遍
                    let known: HashSet<Box<str>> = own.kernel.cids(id, usize::MAX).into_iter().collect();
                    if head.cids.iter().any(|cid| known.contains(cid.as_str()) && !board.knows(cid)) {
                        let words = |id: &str| Some((Box::from(id), board.words(id)?));
                        before = board.boxes().into_iter().filter_map(words).collect();
                        again = true;
                    }
                    let apart = (since != Since::This).then(|| board.clone());
                    board.absorb(&opened, since, self.replica)?;
                    let there = match apart {
                        Some(mut there) => {
                            eprintln!("Peer::board：Mac 上的白板 {id} 不是接着底稿改的，两边有的都留着");
                            there.absorb(&opened, Since::This, self.replica)?;
                            Some(there)
                        }
                        None => None,
                    };
                    (board, there)
                }
                None => (wbz::import(id, file, new_id(), (self.now)())?, None),
            };
            head.cids.iter().for_each(|cid| board.cover(cid));
            let mut twice: Vec<Twice> = Vec::new();
            for one in board.boxes().into_iter().filter(|_| again) {
                let was = before.get(one).cloned().unwrap_or_default();
                let now = board.words(one).filter(|now| *now != was);
                twice.extend(now.map(|now| (one.into(), was, now)));
            }
            // 先存底稿再合：自己这边不能有底稿里没有的号，不然重启以后同一处改动会记成两次
            self.write_draft(&board)?;
            let marks = head.marks[head.marks.len().saturating_sub(MARKS_KEPT)..].to_vec();
            if there.is_none() {
                (note.stamp, note.marks) = (head.stamp.clone(), marks.clone());
            } else {
                // 它缺的还没补上：断在这里的话，下次还要认得出它不是接着底稿改的
                note.stamp = String::new();
            }
            note.wants = self.wants(own.docs, &board);
            self.keep_note(id, &mut note, &board)?;

            let (mut after, changes) = self.join(own, &board, &twice)?;
            let steps = there.as_ref().unwrap_or(&board).steps_to(&after);
            let Some(mut steps) = steps else {
                (note.stamp, note.marks) = (head.stamp, marks);
                self.write_draft(&after)?;
                self.keep_note(id, &mut note, &after)?;
                return Ok(());
            };
            steps["cid"] = json!(self.batch(&mut note));
            steps["base"] = json!(head.stamp);
            let done = own.kernel.cids(id, CIDS_SENT);
            let fresh: Vec<&Box<str>> = done.iter().filter(|cid| !head.cids.contains(&***cid)).collect();
            steps["cids"] = json!(fresh);
            self.write(id, "sent", &changes.pack())?;
            self.keep_note(id, &mut note, &board)?;
            let body = serde_json::to_vec(&steps).expect("都是能写成 JSON 的值");
            let answer = self.send(own.docs, "POST", id, &body, ask)?;
            match answer.status {
                200 => {
                    note.marks = marks;
                    done.iter().for_each(|cid| after.cover(cid));
                    return self.accepted(id, note, &after, &answer.body);
                }
                409 => {
                    board.id = id.into();
                    draft = Some(board);
                }
                other => return Err(why(other)),
            }
        }
        Err("Mac 上一直在改，下次再同步".into())
    }

    /// Mac 上没有这块：自己还有的整块发过去。
    fn fresh(&self, own: &Own, id: &str, mut note: Note, draft: Option<Board>, ask: Ask) -> Result<(), Trouble> {
        let known = draft.is_some();
        let draft = draft.unwrap_or_else(|| Board::new(id, new_id(), Meta::blank()));
        if known {
            self.write_draft(&draft)?;
            self.keep_note(id, &mut note, &draft)?;
        }
        let (mut after, changes) = self.join(own, &draft, &[])?;
        if *after.have() == Have::default() {
            // 两边都没有：新建了还没存盘就断电的
            return Ok(self.write_note(id, &Note::default())?);
        }
        if !after.alive() {
            self.write_draft(&after)?;
            self.keep_note(id, &mut note, &after)?;
            return Ok(());
        }
        self.write(id, "sent", &changes.pack())?;
        let cid = self.batch(&mut note);
        self.write_note(id, &note)?;
        own.kernel.cids(id, CIDS_SENT).iter().for_each(|cid| after.cover(cid));
        let mut whole = after.clone();
        whole.cover(&cid);
        let answer = self.send(own.docs, "PUT", id, &wbz::export_with_cids(&whole), ask)?;
        match answer.status {
            200 => self.accepted(id, note, &after, &answer.body),
            other => Err(why(other)),
        }
    }

    /// 自己的这一块，整份的复印件。没有返回 None。
    fn own(&self, own: &Own, id: &str) -> Result<Option<Board>, String> {
        if !own.kernel.haves().contains_key(id) {
            return Ok(None);
        }
        let changes = own.kernel.changes_of(id, &Have::default()).ok_or("这块白板在 iPad 上读不全")?;
        let mut board = Board::new(id, new_id(), Meta::blank());
        board.merge(&changes, &mut Clock::new(self.replica), new_id())?;
        Ok(Some(board))
    }

    /// 底稿合进自己的，再把自己多的合到底稿的复印件上。返回复印件和多的那些。
    fn join(&self, own: &Own, draft: &Board, twice: &[Twice]) -> Result<(Board, Changes), String> {
        let mine = own.kernel.haves().remove(&draft.id).unwrap_or_default();
        let coming = draft.changes(&mine);
        if !coming.is_empty() && !(mine == Have::default() && !draft.alive()) {
            (own.join)(&coming, twice)?;
        }
        let known: HashSet<Box<str>> = own.kernel.cids(&draft.id, usize::MAX).into_iter().collect();
        let fresh: Vec<&str> = draft.cids().map(|cid| &**cid).filter(|cid| !known.contains(*cid)).collect();
        if !fresh.is_empty() {
            (own.cover)(&draft.id, &fresh);
        }
        let nothing = || Changes {
            from: draft.have().clone(),
            to: draft.have().clone(),
            meta: None,
            items: Vec::new(),
            ..coming
        };
        let changes = own.kernel.changes_of(&draft.id, draft.have());
        let changes = match changes {
            Some(changes) => changes,
            None if mine == Have::default() => nothing(),
            None => return Err("这块白板在 iPad 上读不全".into()),
        };
        let mut after = draft.clone();
        after.merge(&changes, &mut Clock::new(self.replica), new_id())?;
        Ok((after, changes))
    }

    /// 上次发出去的那一批 Mac 做了：底稿补上。
    fn with_sent(&self, id: &str, draft: Option<Board>) -> Result<Board, String> {
        let blob = fs::read(self.path(id, "sent")).map_err(|exc| format!("上次发出的一批读不出来：{exc}"))?;
        let mut board = draft.unwrap_or_else(|| Board::new(id, new_id(), Meta::blank()));
        board.merge(&Changes::unpack(&blob)?, &mut Clock::new(self.replica), new_id())?;
        Ok(board)
    }

    fn accepted(&self, id: &str, mut note: Note, after: &Board, body: &[u8]) -> Result<(), Trouble> {
        #[derive(Deserialize)]
        struct Done {
            stamp: String,
            mark: String,
        }
        let done: Done = serde_json::from_slice(body).map_err(|exc| format!("Mac 的回答看不懂：{exc}"))?;
        self.write_draft(after)?;
        note.stamp = done.stamp;
        note.marks.push(done.mark);
        note.sent = None;
        self.keep_note(id, &mut note, after)?;
        Ok(())
    }

    fn keep_note(&self, id: &str, note: &mut Note, board: &Board) -> Result<(), String> {
        (note.have, note.alive) = (board.have().json(), board.alive());
        self.write_note(id, note)
    }
}

/// 它的文件（版本编号是 `theirs`）是不是接着 `known` 的最后一版改的。不知道就当作不是。
fn follows(known: &[String], theirs: &[String]) -> bool {
    match known.last() {
        None => false,
        Some(last) if theirs.contains(last) => true,
        // 隔得太久，那一版已经挤掉了；近的几版也都没有，才说得通
        Some(_) => theirs.len() >= MARKS_KEPT_THERE && !known.iter().any(|one| theirs.contains(one)),
    }
}

/// 头一行是 JSON，后面是文件内容。
fn framed<T: for<'a> Deserialize<'a>>(body: &[u8]) -> Result<(T, &[u8]), String> {
    let end = body.iter().position(|one| *one == b'\n').ok_or("Mac 的回答不完整")?;
    let head = serde_json::from_slice(&body[..end]).map_err(|exc| format!("Mac 的回答看不懂：{exc}"))?;
    Ok((head, &body[end + 1..]))
}

/// 文件在 `docs/` 里叫什么，不带扩展名。
fn file_name(name: &str) -> Option<String> {
    if let Some(board) = name.strip_prefix("doc-") {
        return is_board_id(board).then(|| board.to_owned());
    }
    is_picture(name).then(|| format!("picture-{name}"))
}

fn on_disk(docs: &Path, name: &str) -> Option<PathBuf> {
    let stem = file_name(name)?;
    let found = |path: &PathBuf| path.file_stem().is_some_and(|one| *one == *stem) && path.is_file();
    fs::read_dir(docs).ok()?.flatten().map(|entry| entry.path()).find(found)
}
