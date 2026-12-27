//! iPad 自己的白板库：像网页一样发消息，看收到什么。
//!
//! 网页真的接在上面用的样子另外查：WB_E2E_OWN=1 跑 tests/e2e（tests/e2e/own_library.py）。

use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use serde_json::{json, Value};
use whiteboard_kernel::host::Host;
use whiteboard_kernel::kernel::{Kernel, Now};

const DAY: u64 = 86_400_000;

/// 一个白板库和连着它的网页。钟由测试拨。
struct Library {
    path: PathBuf,
    now: Arc<AtomicU64>,
    host: Option<Host>,
    heard: Vec<(u64, Option<Value>)>,
}

impl Library {
    fn new(name: &str) -> Library {
        static COUNT: AtomicU64 = AtomicU64::new(0);
        let unique = format!("wbk-host-{}-{}-{name}", std::process::id(), COUNT.fetch_add(1, Ordering::Relaxed));
        let path = std::env::temp_dir().join(unique);
        fs::create_dir_all(&path).unwrap();
        let mut library =
            Library { path, now: Arc::new(AtomicU64::new(1_800_000_000_000)), host: None, heard: Vec::new() };
        library.start();
        library
    }

    fn start(&mut self) {
        self.host = None; // 先放开存储目录
        self.heard.clear(); // 连接的号从头数
        let clock = self.now.clone();
        let now: Now = Arc::new(move || clock.load(Ordering::Relaxed));
        let kernel = Kernel::with(&self.path, now.clone(), self.now.load(Ordering::Relaxed)).unwrap();
        let about = json!({"server": {"name": "test"}, "info": {"version": "9"}});
        self.host = Some(Host::with(kernel, &self.path, now, about).unwrap());
    }

    fn host(&self) -> &Host {
        self.host.as_ref().unwrap()
    }

    fn pass(&self, ms: u64) {
        self.now.fetch_add(ms, Ordering::Relaxed);
    }

    fn say(&mut self, conn: u64, msg: Value) {
        self.pass(1);
        self.host().receive(conn, &msg.to_string());
        self.listen();
    }

    fn listen(&mut self) {
        while let Some((conn, words)) = self.host.as_ref().unwrap().next() {
            self.heard.push((conn, words.map(|words| serde_json::from_str(&words).unwrap())));
        }
    }

    /// 这条连接上次听过之后收到的。
    fn heard(&mut self, conn: u64) -> Vec<Value> {
        self.listen();
        let (mine, others) = std::mem::take(&mut self.heard).into_iter().partition(|(to, _)| *to == conn);
        self.heard = others;
        let mine: Vec<(u64, Option<Value>)> = mine;
        mine.into_iter().map(|(_, words)| words.unwrap_or(json!("断开"))).collect()
    }

    fn one(&mut self, conn: u64, kind: &str) -> Value {
        let heard = self.heard(conn);
        heard.iter().rfind(|msg| msg["t"] == kind).unwrap_or_else(|| panic!("没有 {kind}：{heard:?}")).clone()
    }

    /// 打开一个网页，返回连接和收到的第一条。
    fn page(&mut self, client: &str) -> (u64, Value) {
        let conn = self.host().connect();
        self.say(conn, json!({"t": "hello", "v": 2, "client": client, "device": "ipad", "follow": true}));
        let first = self.heard(conn).remove(0);
        (conn, first)
    }

    fn boards(&self) -> Value {
        serde_json::from_slice(&self.host().request("GET", "/api/boards", b"").body).unwrap()
    }

    fn ids(&self) -> Vec<String> {
        let boards = self.boards();
        boards["boards"].as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap().into()).collect()
    }
}

impl Drop for Library {
    fn drop(&mut self) {
        self.host = None;
        if let Err(exc) = fs::remove_dir_all(&self.path) {
            eprintln!("Library::drop：删不掉 {}：{exc}", self.path.display());
        }
    }
}

fn pen(id: &str) -> Value {
    json!({"id": id, "tool": "pen", "color": "#112233", "w": 3.0, "dev": "", "p": [0.0, 0.0, 1.0, 10.0, 5.0, 1.0]})
}

fn text(id: &str, words: &str) -> Value {
    json!({"id": id, "tool": "text", "color": "#112233", "w": 1.0, "dev": "", "fs": 18.0, "x": words,
           "p": [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]})
}

fn add(cid: &str, one: Value) -> Value {
    json!({"t": "op", "cid": cid, "op": {"op": "add", "strokes": [one]}})
}

fn drawn(msg: &Value) -> Vec<&str> {
    msg["strokes"].as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap()).collect()
}

#[test]
fn an_empty_library_opens_on_a_new_board_and_keeps_what_is_written() {
    let mut library = Library::new("first");
    let (page, first) = library.page("page-one");
    let board = first["board"]["id"].as_str().unwrap().to_owned();
    assert_eq!((&first["t"], &first["info"]["version"]), (&json!("init"), &json!("9")));
    assert_eq!(first["caps"]["write"], true);
    assert_eq!(library.ids(), [&*board]);

    library.say(page, add("page-one-1", pen("s")));
    let ack = library.one(page, "ack");
    assert_eq!((&ack["cid"], &ack["seq"], &ack["op"]["op"]), (&json!("page-one-1"), &json!(1), &json!("add")));
    assert!(library.host().flush());
    library.start();
    let (_, again) = library.page("page-one");
    assert_eq!((again["board"]["id"].as_str().unwrap(), drawn(&again)), (&*board, vec!["s"]));
}

#[test]
fn a_page_that_comes_back_gets_only_what_it_missed() {
    let mut library = Library::new("missed");
    let (a, first) = library.page("page-one");
    let (b, _) = library.page("page-two");
    library.say(a, add("page-one-1", pen("mine")));
    library.host().gone(a);
    library.say(b, add("page-two-1", pen("theirs")));
    let hello = |since: u64, epoch: &str| {
        json!({"t": "hello", "v": 2, "client": "page-one", "follow": true, "board": first["board"]["id"],
               "since": since, "epoch": epoch, "pending": ["page-one-1", "page-one-2"]})
    };
    let back = library.host().connect();
    library.say(back, hello(1, first["epoch"].as_str().unwrap()));
    let got = library.one(back, "sync");
    assert_eq!(got["ops"].as_array().unwrap().len(), 1);
    assert_eq!(got["ops"][0]["strokes"][0]["id"], "theirs");
    // 断开前送到了的那一步不用再发
    assert_eq!(got["applied"], json!(["page-one-1"]));
    // 重开过之后接不上：给整块
    library.host().flush();
    library.start();
    let back = library.host().connect();
    library.say(back, hello(1, first["epoch"].as_str().unwrap()));
    assert_eq!(drawn(&library.one(back, "init")), ["mine", "theirs"]);
}

#[test]
fn a_page_with_another_protocol_or_board_is_turned_away() {
    let mut library = Library::new("refused");
    for (msg, reason) in [
        (json!({"t": "hello", "v": 9}), "version"),
        (json!({"t": "hello", "v": 2, "space": "tests"}), "space"),
        (json!({"t": "hello", "v": 2, "board": "nothere"}), "board"),
        (json!({"t": "hello", "v": 2, "board": "../x"}), "board"),
    ] {
        let conn = library.host().connect();
        library.say(conn, msg);
        let heard = library.heard(conn);
        assert_eq!((&heard[0]["t"], &heard[0]["reason"], &heard[1]), (&json!("error"), &json!(reason), &json!("断开")));
    }
    // 没打招呼就发的不理，坏的也不理
    let conn = library.host().connect();
    library.say(conn, add("c", pen("s")));
    library.host().receive(conn, "{");
    assert!(library.heard(conn).is_empty());
}

#[test]
fn both_pages_typing_in_one_box_are_told_what_became_of_it() {
    let mut library = Library::new("box");
    let (a, _) = library.page("page-one");
    let (b, _) = library.page("page-two");
    library.say(a, add("page-one-1", text("t", "买牛奶")));
    let base = library.one(a, "ack")["op"]["strokes"][0].clone();
    let typed = |cid: &str, words: &str| {
        let mut one = base.clone();
        one["x"] = json!(words);
        json!({"t": "op", "cid": cid, "op": {"op": "update", "strokes": [one]}, "base": {"t": base}})
    };
    library.say(a, typed("page-one-2", "买两盒牛奶"));
    assert!(library.one(a, "ack")["boxes"].is_null()); // 就是它写的，不用再告诉
    library.heard(b);
    library.say(b, typed("page-two-1", "买牛奶和面包"));
    assert_eq!(library.one(b, "ack")["boxes"]["t"]["x"], "买两盒牛奶和面包");
    assert_eq!(library.one(a, "op")["op"]["strokes"][0]["x"], "买两盒牛奶和面包");
}

/// 内核给网页的文字框带着层次的序号，网页改它、删它时原样带回来。
#[test]
fn a_box_read_from_the_library_can_be_changed_and_deleted() {
    let mut library = Library::new("reopened");
    let (page, _) = library.page("page-one");
    for id in ["t", "u"] {
        library.say(page, add(&format!("page-one-{id}"), text(id, "买牛奶")));
    }
    library.host().flush();
    library.start();
    let (page, again) = library.page("page-two");
    let base = json!({"t": again["strokes"][0], "u": again["strokes"][1]});
    let mut changed = base["t"].clone();
    changed["x"] = json!("买面包");
    library
        .say(page, json!({"t": "op", "cid": "page-two-1", "op": {"op": "update", "strokes": [changed]}, "base": base}));
    let ack = library.one(page, "ack");
    assert_eq!((&ack["op"]["strokes"][0]["x"], &ack["boxes"]), (&json!("买面包"), &Value::Null));
    library.say(page, json!({"t": "op", "cid": "page-two-2", "op": {"op": "remove", "ids": ["u"]}, "base": base}));
    assert_eq!(library.one(page, "ack")["op"]["ids"], json!(["u"]));
    // 改了又撤销：等于没改，别人写的不动，告诉它现在的
    let same = [base["t"].clone()];
    library.say(page, json!({"t": "op", "cid": "page-two-4", "op": {"op": "update", "strokes": same}, "base": base}));
    assert_eq!(library.one(page, "ack")["boxes"]["t"]["x"], "买面包");
    // 别人改过的那个，照着旧样子删：留下，告诉它现在的
    library.say(page, json!({"t": "op", "cid": "page-two-3", "op": {"op": "remove", "ids": ["t"]}, "base": base}));
    assert_eq!(library.one(page, "ack")["boxes"]["t"]["x"], "买面包");
}

#[test]
fn boards_are_made_filed_ordered_and_copied() {
    let mut library = Library::new("shelf");
    let (page, first) = library.page("page-one");
    let old = first["board"]["id"].as_str().unwrap().to_owned();
    library.say(page, add("page-one-1", pen("s")));
    library.say(page, json!({"t": "newfolder", "name": " 数学 "}));
    assert_eq!(library.one(page, "boards")["folders"], json!(["数学"]));
    library.say(page, json!({"t": "newboard", "kind": "note", "folder": "数学"}));
    let made = library.one(page, "switch");
    let new = made["board"]["id"].as_str().unwrap().to_owned();
    assert_eq!(
        (&made["board"]["canvas"]["mode"], &made["board"]["data"]["folder"]),
        (&json!("column"), &json!("数学"))
    );
    assert_eq!(library.ids(), [&*new, &*old]);

    library.say(page, json!({"t": "rename", "board": old, "name": "草稿"}));
    library.say(page, json!({"t": "duplicate", "board": old}));
    let copy = library.ids()[2].clone();
    let boards = library.boards();
    assert_eq!((&boards["boards"][2]["name"], &boards["current"]), (&json!("草稿 副本"), &json!(new)));
    library.say(page, json!({"t": "sel", "board": copy}));
    assert_eq!(drawn(&library.one(page, "switch")), ["s"]);
    library.say(page, json!({"t": "order", "ids": [copy, new]}));
    assert_eq!(library.ids(), [&*copy, &*old, &*new]);

    library.say(page, json!({"t": "folder", "board": copy, "folder": "物理"}));
    library.say(page, json!({"t": "renamefolder", "name": "数学", "to": "代数"}));
    assert_eq!(library.one(page, "boards")["folders"], json!(["代数", "物理"]));
    // 改成已经有的名字：不改，网页要换回真正的名字
    library.say(page, json!({"t": "renamefolder", "name": "代数", "to": "物理"}));
    assert_eq!(library.one(page, "boards")["folders"], json!(["代数", "物理"]));
    library.say(page, json!({"t": "delfolder", "name": "代数"}));

    library.host().flush();
    library.start();
    let boards = library.boards();
    assert_eq!((library.ids(), &boards["folders"]), (vec![copy.clone(), old, new], &json!(["物理"])));
    assert_eq!((&boards["current"], &boards["boards"][0]["data"]["folder"]), (&json!(copy), &json!("物理")));
    assert!(boards["boards"][2]["data"]["folder"].is_null());
}

#[test]
fn a_deleted_board_waits_thirty_days_in_the_trash() {
    let mut library = Library::new("trash");
    let (page, first) = library.page("page-one");
    let old = first["board"]["id"].as_str().unwrap().to_owned();
    library.say(page, json!({"t": "folder", "board": old, "folder": "数学"}));
    library.say(page, json!({"t": "delboard", "board": old}));
    let new = library.one(page, "switch")["board"]["id"].as_str().unwrap().to_owned();
    assert_ne!(new, old); // 一块都没有了，就有一块新的
    library.say(page, json!({"t": "purge", "board": new})); // 不在回收站里的不能彻底删
    library.say(page, json!({"t": "delfolder", "name": "数学"}));
    library.say(page, json!({"t": "restore", "board": old}));
    assert_eq!(library.one(page, "boards")["folders"], json!(["数学"]));

    library.say(page, json!({"t": "delboard", "board": old}));
    library.pass(29 * DAY);
    library.host().flush();
    assert_eq!(library.ids().len(), 2);
    library.pass(DAY);
    library.host().flush();
    assert_eq!(library.ids(), [&*new]);
    library.start();
    assert_eq!(library.ids(), [&*new]);
}

#[test]
fn pages_see_each_other_and_a_silent_one_lets_go_of_its_box() {
    let mut library = Library::new("devices");
    let (a, first) = library.page("page-one");
    let board = first["board"]["id"].clone();
    let (b, second) = library.page("page-two");
    let labels = |msg: &Value| -> Vec<String> {
        msg["devices"].as_array().unwrap().iter().map(|one| one["label"].as_str().unwrap().into()).collect()
    };
    assert_eq!(labels(&second), ["iPad", "iPad 2"]);
    assert_eq!(labels(&library.one(a, "devices")), ["iPad", "iPad 2"]);

    let view = json!({"board": board, "x0": 0, "y0": 0, "x1": 10, "y1": 10});
    library.say(b, json!({"t": "view", "name": "客厅的 iPad", "view": view, "editing": "t:1"}));
    let told = library.one(a, "devices");
    assert_eq!((labels(&told)[1].as_str(), &told["devices"][1]["editing"]), ("客厅的 iPad", &json!("t:1")));
    library.say(b, json!({"t": "view", "view": {"board": board, "x0": 5, "y0": 0, "x1": 1, "y1": 1}}));
    assert!(library.heard(a).is_empty()); // 看不懂的视野不算，框也还占着
    library.pass(10_000);
    library.host().flush();
    assert!(library.one(a, "devices")["devices"][1]["editing"].is_null());
    library.host().gone(b);
    assert_eq!(labels(&library.one(a, "devices")), ["iPad"]);

    // 写到一半的笔画别人马上看到，自己不用
    let (c, _) = library.page("page-three");
    library.heard(a);
    library.say(c, json!({"t": "live", "id": "s", "p": [1, 2, 1]}));
    assert_eq!(library.one(a, "live")["src"], "page-three");
    assert!(library.heard(c).is_empty());
}

#[test]
fn a_page_that_may_only_read_changes_nothing() {
    let mut library = Library::new("readonly");
    library.page("page-one");
    let conn = library.host().connect();
    library.say(conn, json!({"t": "hello", "v": 2, "client": "reader", "follow": true, "readonly": true}));
    assert_eq!(library.one(conn, "init")["caps"]["write"], false);
    library.say(conn, add("reader-1", pen("s")));
    assert_eq!(library.one(conn, "ack")["rejected"], "denied");
    library.say(conn, json!({"t": "newboard"}));
    assert_eq!(library.ids().len(), 1);
}

#[test]
fn a_page_cannot_change_what_belongs_to_the_library_through_an_operation() {
    let mut library = Library::new("protected");
    let (page, _) = library.page("page-one");
    let trash = json!({"op": "meta", "meta": {"data": {"trashed": 1}}});
    library.say(page, json!({"t": "op", "cid": "page-one-1", "op": trash}));
    assert_eq!(library.one(page, "ack")["rejected"], "denied");
}

#[test]
fn when_the_disk_refuses_every_page_is_told_and_told_again_when_it_is_fine() {
    let mut library = Library::new("unsaved");
    let (page, _) = library.page("page-one");
    library.host().flush();
    library.heard(page);
    // 目录换成一个文件：新的内容写不进去
    let (boards, away) = (library.path.join("boards"), library.path.join("away"));
    fs::rename(&boards, &away).unwrap();
    fs::write(&boards, "").unwrap();
    library.say(page, add("page-one-1", pen("s")));
    assert!(!library.host().flush());
    assert_eq!(library.one(page, "unsaved")["reason"], "error");
    let (_, late) = library.page("page-two");
    assert_eq!(late["unsaved"], "error");
    fs::remove_file(&boards).unwrap();
    fs::rename(&away, &boards).unwrap();
    assert!(library.host().flush());
    assert!(library.one(page, "unsaved")["reason"].is_null());
}

#[test]
fn a_thumbnail_is_kept_and_other_addresses_are_not_here() {
    let mut library = Library::new("http");
    let (_, first) = library.page("page-one");
    let path = format!("/api/thumb/{}", first["board"]["id"].as_str().unwrap());
    let blank = library.host().request("GET", &path, b"");
    assert_eq!((blank.status, blank.kind), (200, "image/png"));
    assert_eq!(library.host().request("POST", &path, b"<svg>").status, 400);
    assert_eq!(library.host().request("POST", &path, b"\x89PNG1234").status, 200);
    assert_eq!(library.host().request("GET", &path, b"").body, b"\x89PNG1234");
    assert_eq!(library.host().request("POST", "/api/thumb/nothere", b"\x89PNG1234").status, 404);
    assert_eq!(library.host().request("GET", "/api/export/x", b"").status, 404);
}
