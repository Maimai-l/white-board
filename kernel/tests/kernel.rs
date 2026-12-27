//! 整个白板库：存盘、坏文件、写不下、几台设备之间、.wbz。

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use serde_json::{json, Value};
use whiteboard_kernel::board::Receipt;
use whiteboard_kernel::kernel::{Event, Kernel};

struct Dir(PathBuf);

impl Dir {
    fn new(name: &str) -> Dir {
        static COUNT: AtomicU64 = AtomicU64::new(0);
        let unique = format!("wbk-{}-{}-{name}", std::process::id(), COUNT.fetch_add(1, Ordering::Relaxed));
        let path = std::env::temp_dir().join(unique);
        fs::create_dir_all(&path).unwrap();
        Dir(path)
    }
    fn file(&self, id: &str) -> PathBuf {
        self.0.join("boards").join(format!("{id}.wbk"))
    }
}

impl Drop for Dir {
    fn drop(&mut self) {
        if let Err(exc) = fs::remove_dir_all(&self.0) {
            eprintln!("Dir::drop：删不掉 {}：{exc}", self.0.display());
        }
    }
}

fn open(dir: &Dir) -> Kernel {
    Kernel::open(&dir.0).unwrap()
}

fn shown(kernel: &Kernel, id: &str) -> Value {
    serde_json::from_str(&kernel.snapshot(id).expect("没有这块")).unwrap()
}

fn pen(id: &str) -> Value {
    json!({"id": id, "tool": "pen", "color": "#112233", "w": 3.0, "dev": "", "p": [0.0, 0.0, 1.0, 10.0, 5.0, 1.0]})
}

fn text(id: &str, words: &str) -> Value {
    json!({"id": id, "tool": "text", "color": "#112233", "w": 1.0, "dev": "", "fs": 18.0, "x": words,
           "p": [0.0, 0.0, 0.0, 200.0, 40.0, 0.0]})
}

fn add(kernel: &Kernel, board: &str, one: Value) {
    let receipt = kernel.apply(board, "", &json!({"op": "add", "strokes": [one]}).to_string(), "");
    assert!(matches!(receipt, Receipt::Applied { .. }), "{receipt:?}");
}

fn sync(a: &Kernel, b: &Kernel) {
    for (from, to) in [(a, b), (b, a)] {
        for blob in from.changes_for(&to.have()).unwrap() {
            to.merge(&blob).unwrap();
        }
    }
    assert!(a.changes_for(&b.have()).unwrap().is_empty());
    assert!(b.changes_for(&a.have()).unwrap().is_empty());
    assert_eq!(a.boards(), b.boards());
}

#[test]
fn what_was_saved_is_there_after_opening_again() {
    let dir = Dir::new("again");
    let kernel = open(&dir);
    kernel.open_board("b", Some(&json!({"name": "数学"}))).unwrap().unwrap();
    add(&kernel, "b", pen("s"));
    add(&kernel, "b", text("t", "买牛奶"));
    kernel.apply("b", "c1", r#"{"op":"remove","ids":["s"]}"#, "");
    let before = shown(&kernel, "b");
    assert!(kernel.flush().is_empty());
    assert_eq!(kernel.take_events().last(), Some(&Event::Saved("b".into(), 3)));
    // 没有新的改动就不再写盘
    kernel.flush();
    assert!(kernel.take_events().is_empty());
    add(&kernel, "b", pen("not-saved"));
    drop(kernel);

    let kernel = open(&dir);
    assert_eq!(kernel.boards()["b"]["name"], "数学");
    let after = shown(&kernel, "b");
    assert_eq!((&after["strokes"], &after["meta"]), (&before["strokes"], &before["meta"]));
    assert_ne!(after["epoch"], before["epoch"]);
    // 重启之后，回执丢了重发的还是只做一次；撤销还能要回删掉的
    add(&kernel, "b", pen("s2"));
    let again = kernel.apply("b", "c1", r#"{"op":"remove","ids":["s2"]}"#, "");
    assert_eq!(again, Receipt::Unchanged { seq: 1 });
    kernel.apply("b", "", &json!({"op": "restore", "strokes": [pen("s")]}).to_string(), "");
    assert_eq!(shown(&kernel, "b")["strokes"].as_array().unwrap().len(), 3);
}

/// 什么都不缺时看文件头就够了：几百块白板每次连上都读一遍内容，要等很久。
#[test]
fn a_board_the_other_has_in_full_is_not_read() {
    let dir = Dir::new("unread");
    let kernel = open(&dir);
    kernel.open_board("b", Some(&json!({}))).unwrap();
    add(&kernel, "b", pen("s"));
    let have = kernel.have();
    kernel.flush();
    drop(kernel);
    let kernel = open(&dir);
    fs::write(dir.file("b"), "读了就会认为是坏的").unwrap();
    assert!(kernel.changes_for(&have).unwrap().is_empty());
    assert_eq!(kernel.have(), have); // 认出是坏的就不会再说自己有
}

#[test]
fn only_one_program_opens_the_same_library() {
    let dir = Dir::new("lock");
    let first = open(&dir);
    assert!(Kernel::open(&dir.0).is_err());
    drop(first);
    open(&dir);
}

#[test]
fn a_damaged_file_is_shown_locked_and_never_written() {
    let dir = Dir::new("damaged");
    let kernel = open(&dir);
    kernel.open_board("b", Some(&json!({}))).unwrap();
    (0..50).for_each(|i| add(&kernel, "b", pen(&format!("s{i}"))));
    kernel.flush();
    drop(kernel);
    let whole = fs::read(dir.file("b")).unwrap();
    let mut newer = whole.clone();
    newer[4] = 9;
    // 截断在每一处、改掉每一个字节，都要认出来
    let cut = (0..whole.len()).step_by(7).map(|end| whole[..end].to_vec());
    let flipped = (0..whole.len()).step_by(3).map(|i| {
        let mut one = whole.clone();
        one[i] ^= 1 << (i % 8);
        one
    });
    for blob in cut.chain(flipped).chain([newer]) {
        fs::write(dir.file("b"), &blob).unwrap();
        let kernel = open(&dir);
        let found = shown(&kernel, "b");
        assert!(found["locked"]["reason"].is_string(), "{found}");
        let receipt = kernel.apply("b", "", &json!({"op": "clear"}).to_string(), "");
        assert_eq!(receipt, Receipt::Rejected { seq: 0, reason: "locked" });
        assert!(kernel.edit_meta("b", &json!({"name": "x"}), false).is_none());
        kernel.flush();
        assert_eq!(fs::read(dir.file("b")).unwrap(), blob);
    }
}

fn count(kernel: &Kernel, id: &str) -> usize {
    shown(kernel, id)["strokes"].as_array().unwrap().len()
}

/// 一块白板，存了三次：整块（100 笔）、再一笔、再一笔。返回每次存完的文件。
fn saved_three_times(dir: &Dir) -> [Vec<u8>; 3] {
    let kernel = open(dir);
    kernel.open_board("b", Some(&json!({"name": "旧"}))).unwrap();
    (0..100).for_each(|i| add(&kernel, "b", pen(&format!("s{i}"))));
    [None, Some("one"), Some("two")].map(|id| {
        id.into_iter().for_each(|id| add(&kernel, "b", pen(id)));
        assert!(kernel.flush().is_empty());
        fs::read(dir.file("b")).unwrap()
    })
}

#[test]
fn saving_one_more_stroke_only_adds_to_the_file() {
    let dir = Dir::new("append");
    let [whole, one, two] = saved_three_times(&dir);
    assert!(one.starts_with(&whole) && two.starts_with(&one));
    assert!(one.len() - whole.len() < 300, "{}", one.len() - whole.len());
    let kernel = open(&dir);
    kernel.edit_meta("b", &json!({"name": "新"}), false).unwrap();
    assert!(kernel.flush().is_empty());
    drop(kernel);
    // 只列名字时不读内容，也要看到后面改的
    let kernel = open(&dir);
    assert_eq!(kernel.boards()["b"]["name"], "新");
    assert_eq!(count(&kernel, "b"), 102);
    kernel.delete("b");
    kernel.flush();
    drop(kernel);
    assert_eq!(open(&dir).boards(), json!({}));
}

/// 存到一半断电：最后那段停在任何一个字节，前面的都在，之后接着写也不坏。
#[test]
fn a_save_cut_short_by_a_power_failure_loses_only_that_save() {
    let dir = Dir::new("power");
    let [_, one, two] = saved_three_times(&dir);
    for end in one.len() + 1..two.len() {
        // 长度已经改了、内容还没落盘时，后面是一串 0
        for blob in [two[..end].to_vec(), [&two[..end], &vec![0; two.len() - end]].concat()] {
            if blob == two {
                continue;
            }
            fs::write(dir.file("b"), &blob).unwrap();
            let kernel = open(&dir);
            assert_eq!(count(&kernel, "b"), 101, "停在第 {end} 个字节");
            add(&kernel, "b", pen("three"));
            assert!(kernel.flush().is_empty());
            drop(kernel);
            assert_eq!(count(&open(&dir), "b"), 102, "停在第 {end} 个字节");
        }
    }
}

/// 坏的后面还有完整的一段：不是没写完，不能当作没有。
#[test]
fn damage_in_the_middle_locks_the_board() {
    let dir = Dir::new("middle");
    let [whole, one, two] = saved_three_times(&dir);
    for at in whole.len()..one.len() {
        let mut blob = two.clone();
        blob[at] ^= 1 << (at % 8);
        fs::write(dir.file("b"), &blob).unwrap();
        let kernel = open(&dir);
        assert_eq!(shown(&kernel, "b")["locked"]["reason"], "corrupt", "第 {at} 个字节");
        kernel.flush();
        assert_eq!(fs::read(dir.file("b")).unwrap(), blob);
    }
}

#[test]
fn a_file_that_grew_too_long_is_written_whole_again() {
    let dir = Dir::new("tidy");
    let kernel = open(&dir);
    kernel.open_board("b", Some(&json!({}))).unwrap();
    let points: Vec<f64> = (1..=3000u64).map(|i| (i.pow(3) * 48_271 % 65_537 % 1000) as f64).collect();
    add(&kernel, "b", pen("s"));
    let mut largest = 0;
    for i in 0..400 {
        let mut one = pen("s");
        one["p"] = points.iter().map(|x| x + f64::from(i)).collect::<Vec<_>>().into();
        kernel.apply("b", "", &json!({"op": "update", "strokes": [one]}).to_string(), "");
        assert!(kernel.flush().is_empty());
        largest = largest.max(fs::metadata(dir.file("b")).unwrap().len());
    }
    let before = shown(&kernel, "b");
    drop(kernel);
    assert!((256 * 1024..400 * 1024).contains(&largest), "{largest}");
    assert_eq!(shown(&open(&dir), "b")["strokes"], before["strokes"]);
}

#[test]
fn a_failed_save_is_reported_keeps_the_old_file_and_is_tried_again() {
    let dir = Dir::new("full");
    let kernel = open(&dir);
    kernel.open_board("b", Some(&json!({}))).unwrap();
    kernel.flush();
    let old = fs::read(dir.file("b")).unwrap();
    add(&kernel, "b", pen("s"));
    // 文件不是上次写完的样子：不往后接，报一次没存上，下次整块重写
    let longer = [&old[..], b"x"].concat();
    fs::write(dir.file("b"), &longer).unwrap();
    assert!(kernel.flush().contains_key("b"));
    assert_eq!(fs::read(dir.file("b")).unwrap(), longer);
    // 临时文件的位置被一个目录占着：建不了文件
    let blocked = dir.0.join("boards/b.tmp");
    fs::create_dir(&blocked).unwrap();
    fs::write(blocked.join("x"), "").unwrap();
    kernel.take_events();
    assert!(kernel.flush().contains_key("b"));
    assert!(matches!(&kernel.take_events()[..], [Event::Failed(id, _)] if &**id == "b"));
    assert_eq!(fs::read(dir.file("b")).unwrap(), longer);
    fs::remove_dir_all(blocked).unwrap();
    assert!(kernel.flush().is_empty());
    drop(kernel);
    assert_eq!(shown(&open(&dir), "b")["strokes"].as_array().unwrap().len(), 1);
}

#[test]
fn two_devices_exchange_whole_libraries() {
    let (a, b) = (Dir::new("a"), Dir::new("b"));
    let (mac, pad) = (open(&a), open(&b));
    mac.open_board("one", Some(&json!({"name": "一"}))).unwrap();
    pad.open_board("two", Some(&json!({"name": "二"}))).unwrap();
    add(&mac, "one", text("t", "一起写"));
    sync(&mac, &pad);
    assert_eq!(pad.boards()["one"]["name"], "一");

    // 一边删整块、一边在上面写：留下
    assert!(mac.delete("one"));
    add(&pad, "one", pen("late"));
    assert!(mac.snapshot("one").is_none());
    sync(&mac, &pad);
    assert_eq!(shown(&mac, "one")["strokes"].as_array().unwrap().len(), 2);

    // 没人再写就删得掉，重开也不回来
    assert!(pad.delete("one"));
    sync(&mac, &pad);
    assert!(mac.snapshot("one").is_none());
    mac.flush();
    drop(mac);
    let mac = open(&a);
    assert_eq!(mac.boards().as_object().unwrap().keys().collect::<Vec<_>>(), ["two"]);
    sync(&mac, &pad);
    assert!(mac.snapshot("one").is_none());
}

#[test]
fn saving_in_another_thread_loses_nothing() {
    let dir = Dir::new("threads");
    let kernel = Arc::new(open(&dir));
    kernel.open_board("b", Some(&json!({}))).unwrap();
    std::thread::scope(|scope| {
        for writer in 0..2 {
            let kernel = &kernel;
            scope.spawn(move || (0..200).for_each(|i| add(kernel, "b", pen(&format!("s{writer}-{i}")))));
        }
        scope.spawn(|| (0..30).for_each(|_| assert!(kernel.flush().is_empty())));
    });
    kernel.flush();
    drop(kernel);
    assert_eq!(shown(&open(&dir), "b")["strokes"].as_array().unwrap().len(), 400);
}

// ---------------------------------------------------------------- .wbz

fn compat() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../tests/fixtures/compat")
}

fn unzip(blob: &[u8]) -> Value {
    serde_json::from_reader(flate2::read::ZlibDecoder::new(blob)).unwrap()
}

#[test]
fn old_files_come_in_and_go_out_unchanged() {
    let expected: Value = serde_json::from_slice(&fs::read(compat().join("expected.json")).unwrap()).unwrap();
    for (id, expected) in expected["boards"].as_object().unwrap() {
        let blob = fs::read(compat().join(format!("data/boards/{id}.wbz"))).unwrap();
        let dir = Dir::new(id);
        let kernel = open(&dir);
        kernel.import_wbz(id, &blob).unwrap();
        let first = shown(&kernel, id);
        assert_eq!(first["strokes"], expected["strokes"], "{id}");
        // 旧字段（kind）换成现在的画布、背景由应用做，这里看文件里本来就有的
        for key in ["name", "created", "updated"] {
            assert_eq!(first["meta"][key], expected["meta"][key], "{id} 的 {key}");
        }
        // 旧文件里背景是一个字，现在是 {"pattern"}
        assert_eq!(first["meta"]["background"]["pattern"], expected["file"]["meta"]["background"], "{id}");
        // 笔迹一个字节都不变
        let exported = kernel.export_wbz(id).unwrap();
        assert_eq!(unzip(&exported)["strokes"], expected["file"]["strokes"], "{id}");
        // 存盘重开、再导入再导出，都一样
        kernel.flush();
        drop(kernel);
        let kernel = open(&dir);
        assert_eq!(kernel.export_wbz(id).unwrap(), exported);
        kernel.import_wbz("other", &exported).unwrap();
        assert_eq!(shown(&kernel, "other")["strokes"], first["strokes"]);
        assert_eq!(unzip(&kernel.export_wbz("other").unwrap())["strokes"], unzip(&exported)["strokes"]);
    }
}

#[test]
fn the_same_file_imported_on_two_devices_stays_one() {
    let (a, b) = (Dir::new("a"), Dir::new("b"));
    let (mac, pad) = (open(&a), open(&b));
    mac.open_board("src", Some(&json!({"name": "原来的"}))).unwrap();
    add(&mac, "src", text("t", "买牛奶"));
    add(&mac, "src", pen("s"));
    let file = mac.export_wbz("src").unwrap();
    mac.import_wbz("b", &file).unwrap();
    pad.import_wbz("b", &file).unwrap();
    // 导入之后、见面之前各自又改了
    kernel_type(&mac, "两盒", 1);
    kernel_type(&pad, "！", 3);
    sync(&mac, &pad);
    let now = shown(&pad, "b");
    assert_eq!(now["strokes"].as_array().unwrap().len(), 2);
    assert_eq!(now["strokes"][0]["x"], "买两盒牛奶！");
}

/// 同一块白板先后导出的两份，在两台上各导入一份：没改过的文字框不能变成两遍。
#[test]
fn two_copies_of_a_board_imported_apart_do_not_double_the_words() {
    let (a, b) = (Dir::new("a"), Dir::new("b"));
    let (mac, pad) = (open(&a), open(&b));
    mac.open_board("src", Some(&json!({}))).unwrap();
    add(&mac, "src", text("t", "买牛奶"));
    let first = mac.export_wbz("src").unwrap();
    add(&mac, "src", pen("later"));
    mac.import_wbz("b", &first).unwrap();
    pad.import_wbz("b", &mac.export_wbz("src").unwrap()).unwrap();
    sync(&mac, &pad);
    let now = shown(&mac, "b");
    assert_eq!((&now["strokes"][0]["x"], &now["strokes"][1]["id"]), (&json!("买牛奶"), &json!("later")));
}

fn kernel_type(kernel: &Kernel, words: &str, at: usize) {
    kernel.apply("b", "", &json!({"op": "splice", "id": "t", "at": at, "del": 0, "ins": words}).to_string(), "");
}

#[test]
fn a_file_with_one_unreadable_stroke_is_refused_whole() {
    use std::io::Write;
    let dir = Dir::new("bad");
    let kernel = open(&dir);
    for (blob, why) in [
        (json!({"v": 3, "meta": {}, "strokes": [{"id": "s", "tool": "pen", "p": "AAAA"}]}), "第 1 笔"),
        (json!({"v": 5, "meta": {}, "strokes": []}), "更新的版本"),
    ] {
        let mut packer = flate2::write::ZlibEncoder::new(Vec::new(), Default::default());
        packer.write_all(blob.to_string().as_bytes()).unwrap();
        let reason = kernel.import_wbz("b", &packer.finish().unwrap()).unwrap_err();
        assert!(reason.contains(why), "{reason}");
    }
    assert!(kernel.import_wbz("b", b"not a file").is_err());
    assert!(kernel.snapshot("b").is_none());
}

/// 弄坏开头那段的内容，头还是好的：只看文件头的话不会发现，一读内容就会。
fn spoil_contents(dir: &Dir, id: &str) {
    let mut blob = fs::read(dir.file(id)).unwrap();
    let second = blob.windows(4).rposition(|four| four == b"WBP1").unwrap();
    blob[second - 1] ^= 1;
    fs::write(dir.file(id), blob).unwrap();
}

#[test]
fn boards_nobody_needs_are_not_read_to_compare_two_libraries() {
    let (left, right) = (Dir::new("left"), Dir::new("right"));
    let (a, b) = (open(&left), open(&right));
    for id in ["same", "changed", "gone"] {
        a.open_board(id, Some(&json!({"name": id}))).unwrap();
        add(&a, id, pen("s"));
        a.flush();
        // 接在文件后面的几段也要算进去
        add(&a, id, text("t", id));
        a.flush();
    }
    a.delete("gone");
    a.flush();
    sync(&a, &b);
    b.flush();
    add(&a, "changed", pen("more"));
    a.flush();
    let known = (a.have(), b.have());
    drop((a, b));

    // 没有改动的那块读一读就会发现坏了：没有发现，就是没有读
    spoil_contents(&left, "same");
    spoil_contents(&left, "gone");
    let (a, b) = (open(&left), open(&right));
    assert_eq!((a.have(), b.have()), known);
    assert!(b.changes_for(&a.have()).unwrap().is_empty());
    let blobs = a.changes_for(&b.have()).unwrap();
    assert_eq!(blobs.len(), 1);
    b.merge(&blobs[0]).unwrap();
    assert_eq!(count(&b, "changed"), 3);
    assert_eq!(a.boards().as_object().unwrap().len(), 2);
    assert!(a.snapshot("same").unwrap().contains("corrupt"));
}
