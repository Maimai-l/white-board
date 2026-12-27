//! 032「合并规则」和「文字框怎么合」，每条一个。先让两台有同一块板，断开各做各的，再连上。

mod common;
use common::*;
use serde_json::{json, Value};
use whiteboard_kernel::board::Receipt;

/// 两台都有 `strokes` 的板，a 的钟比 b 早一秒。
fn pair(strokes: &[serde_json::Value]) -> (Device, Device) {
    let (mut a, mut b) = (Device::new(11, 1_000_000), Device::new(12, 1_001_000));
    if !strokes.is_empty() {
        a.did(add(strokes));
    }
    sync(&mut a, &mut b);
    (a, b)
}

fn ids(device: &Device) -> Vec<String> {
    content(device).1.as_array().unwrap().iter().map(|one| one["id"].as_str().unwrap().into()).collect()
}

#[test]
fn both_write_and_everything_stays_in_the_same_order() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    a.did(add(&[stroke("a1", 0.0)])).did(add(&[stroke("a2", 0.0)]));
    b.did(add(&[stroke("b1", 0.0)]));
    sync(&mut a, &mut b);
    assert_eq!(ids(&a), ["s", "a1", "b1", "a2"]);
}

#[test]
fn words_typed_in_different_places_are_all_kept() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    a.write("买牛奶和鸡蛋");
    b.write("买两盒牛奶");
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "买两盒牛奶和鸡蛋");
}

/// 页面里打到 20000 个字为止。两边合起来超过了照样收下，存盘、再打开、接着改都行。
#[test]
fn words_that_together_pass_the_typing_limit_are_all_kept() {
    let (mut a, mut b) = pair(&[text("t", "中间")]);
    a.write(&format!("{}中间", "前".repeat(15_000)));
    b.write(&format!("中间{}", "后".repeat(15_000)));
    sync(&mut a, &mut b);
    let both = format!("{}中间{}", "前".repeat(15_000), "后".repeat(15_000));
    assert_eq!(a.words("t"), both);
    a.restart(21);
    a.write(&format!("{both}！"));
    sync(&mut a, &mut b);
    assert_eq!(b.words("t"), format!("{both}！"));
}

#[test]
fn the_same_place_changed_twice_keeps_both_next_to_each_other() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    a.write("买两盒牛奶");
    b.write("买三盒牛奶");
    sync(&mut a, &mut b);
    assert!(["买两盒三盒牛奶", "买三盒两盒牛奶"].contains(&&*a.words("t")), "{}", a.words("t"));
}

/// 一个字一个字打（拼音上屏、英文逐键），中间还回头改过，也不会和另一台的字一个隔一个。
#[test]
fn what_one_device_types_stays_together() {
    for seed in 0..40 {
        let (mut a, mut b) = pair(&[text("t", "开头结尾")]);
        a.restart(100 + seed);
        b.restart(200 + seed * 7);
        for i in 1..=6 {
            a.write(&format!("开头{}结尾", &"一二三四五六"[..i * 3]));
            b.write(&format!("开头{}结尾", &"ABCDEF"[..i]));
            if seed % 3 == 0 && i == 3 {
                a.restart(300 + seed); // 打到一半重启过，换了号
            }
        }
        sync(&mut a, &mut b);
        let words = a.words("t");
        assert!(["开头一二三四五六ABCDEF结尾", "开头ABCDEF一二三四五六结尾"].contains(&&*words), "{words}");
    }
}

#[test]
fn one_moves_the_box_while_the_other_types() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    let one = a.shown("t").unwrap();
    a.did(update(&[with(one.clone(), json!({"p": [500.0, 300.0, 0.0, 700.0, 340.0, 0.0]}))]));
    // 打字让框变高：发出来的整份里位置还是旧的
    b.did(update(&[with(one, json!({"x": "买牛奶和鸡蛋", "p": [0.0, 0.0, 0.0, 200.0, 80.0, 0.0]}))]));
    sync(&mut a, &mut b);
    let one = a.shown("t").unwrap();
    assert_eq!(one["x"], "买牛奶和鸡蛋");
    assert_eq!(one["p"], json!([500.0, 300.0, 0.0, 700.0, 380.0, 0.0]));
}

#[test]
fn colour_size_and_bold_are_merged_on_their_own() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    let one = a.shown("t").unwrap();
    a.did(update(&[with(one.clone(), json!({"color": "#ff0000"}))]))
        .did(update(&[with(one.clone(), json!({"color": "#ff0000", "b": [1, 3]}))]));
    b.did(update(&[with(one.clone(), json!({"fs": 36.0}))]));
    b.did(update(&[with(one, json!({"fs": 36.0, "x": "快去买牛奶吧"}))]));
    sync(&mut a, &mut b);
    let one = a.shown("t").unwrap();
    // 粗体跟着「牛奶」走，紧挨着后面打的「吧」不跟着变粗
    assert_eq!(
        (&one["color"], &one["fs"], &one["x"], &one["b"]),
        (&json!("#ff0000"), &json!(36.0), &json!("快去买牛奶吧"), &json!([3, 5]))
    );
}

#[test]
fn line_breaks_worked_out_for_other_words_are_not_handed_on() {
    let (mut a, mut b) = pair(&[with(text("t", "买牛奶和鸡蛋"), json!({"br": [3]}))]);
    assert_eq!(b.shown("t").unwrap()["br"], json!([3]));
    a.did(update(&[with(text("t", "买牛奶和鸡蛋还有面包"), json!({"br": [3, 6]}))]));
    b.did(update(&[with(text("t", "快买牛奶和鸡蛋"), json!({"br": [4]}))]));
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "快买牛奶和鸡蛋还有面包");
    assert!(a.shown("t").unwrap().get("br").is_none());
}

#[test]
fn a_box_deleted_while_the_other_types_stays_with_the_new_words() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    a.did(remove("t"));
    b.write("买牛奶和鸡蛋");
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "买牛奶和鸡蛋");
    // 知道以后再删，就真的没了；旧的改动再送来也不会复活
    let old = b.missing(&Default::default());
    a.did(remove("t"));
    assert!(a.merge(&old).ops.is_empty());
    sync(&mut a, &mut b);
    assert_eq!(b.words("t"), "（没有了）");
}

#[test]
fn a_new_box_sent_again_after_someone_deleted_it_does_not_come_back() {
    let (mut a, mut b) = pair(&[]);
    a.did(add(&[text("t", "买牛奶")]));
    sync(&mut a, &mut b);
    b.did(remove("t"));
    sync(&mut a, &mut b);
    // 回执丢了，页面又发一次；换了 cid 也一样
    a.apply(add(&[text("t", "买牛奶")]));
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "（没有了）");
}

#[test]
fn undoing_a_delete_does_not_double_the_words() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶")]);
    let one = a.shown("t").unwrap();
    a.did(remove("t")).did(json!({"op": "restore", "strokes": [one]}));
    b.write("买牛奶和鸡蛋");
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "买牛奶和鸡蛋");
}

#[test]
fn erased_on_one_and_moved_on_the_other_leaves_the_moved_one() {
    for a_first in [true, false] {
        let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
        a.now += if a_first { 0 } else { 1_000_000 };
        a.did(remove("s"));
        b.did(update(&[with(stroke("s", 300.0), json!({"n": 0}))]));
        sync(&mut a, &mut b);
        assert_eq!(a.shown("s").unwrap()["p"][0], 300.0);
    }
}

#[test]
fn erased_on_both_is_gone() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    a.did(remove("s"));
    b.did(remove("s"));
    sync(&mut a, &mut b);
    assert!(ids(&a).is_empty());
}

/// 橡皮蹭掉一点的同时另一台把它挪走：蹭掉的地方是按旧位置记的，套到新位置上会擦掉没人擦过的墨。
#[test]
fn a_rub_made_at_the_old_place_does_not_hide_ink_at_the_new_place() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    b.now += 1_000_000;
    a.did(update(&[stroke("s", 300.0)]));
    b.did(json!({"op": "mask", "masks": [{"id": "s", "m": [[5.0, 0.0, 0.0, 20.0, 0.0]]}]}));
    sync(&mut a, &mut b);
    let one = a.shown("s").unwrap();
    assert_eq!((one["p"][0].as_f64(), one.get("m")), (Some(300.0), None));
    // 只有一边动过时遮罩照常
    a.did(json!({"op": "mask", "masks": [{"id": "s", "m": [[5.0, 300.0, 0.0, 320.0, 0.0]]}]}));
    sync(&mut a, &mut b);
    assert_eq!(b.shown("s").unwrap()["m"][0][1], 300.0);
}

#[test]
fn a_board_deleted_while_the_other_writes_stays() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    a.delete_board();
    assert!(!a.board.alive());
    b.did(add(&[stroke("new", 50.0)]));
    sync(&mut a, &mut b);
    assert!(a.board.alive() && b.board.alive());
    assert_eq!(ids(&a), ["s", "new"]);
    // 知道以后再删，两台都没有了，重启之后也没有
    a.delete_board();
    sync(&mut a, &mut b);
    a.restart(21);
    assert!(!a.board.alive() && !b.board.alive());
}

/// 先看谁见过谁的改动，和钟无关。
#[test]
fn a_change_made_after_seeing_another_wins_even_with_a_slow_clock() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    a.now += 90 * 24 * 3600 * 1000; // 快三个月
    a.did(update(&[stroke("s", 100.0)]));
    sync(&mut a, &mut b);
    b.did(update(&[stroke("s", 200.0)]));
    sync(&mut a, &mut b);
    assert_eq!(a.shown("s").unwrap()["p"][0], 200.0);
}

/// 互相没见过才比时间：离线三天的旧改动，盖不掉别人刚写的，哪怕它攒了很多次改动。
#[test]
fn an_old_change_from_offline_does_not_cover_a_recent_one() {
    let (mut a, mut b) = pair(&[stroke("s", 0.0)]);
    for x in 1..50 {
        a.did(update(&[stroke("s", f64::from(x))]));
    }
    b.now += 3 * 24 * 3600 * 1000;
    b.did(update(&[stroke("s", 700.0)]));
    sync(&mut a, &mut b);
    assert_eq!(a.shown("s").unwrap()["p"][0], 700.0);
}

#[test]
fn names_folders_and_other_fields_are_merged_on_their_own() {
    let (mut a, mut b) = pair(&[]);
    a.did(json!({"op": "meta", "meta": {"name": "线性代数", "data": {"folder": "数学"}}}));
    b.did(json!({"op": "meta", "meta": {"background": {"pattern": "dots"}, "data": {"page": 3}}}));
    sync(&mut a, &mut b);
    let meta = content(&a).0;
    assert_eq!((&meta["name"], &meta["background"]["pattern"]), (&json!("线性代数"), &json!("dots")));
    assert_eq!(meta["data"], json!({"folder": "数学", "page": 3}));
}

/// 正文后面跟着表情时，位置按 UTF-16 数，粗体照样对得上。
#[test]
fn places_in_the_words_are_counted_in_utf16() {
    let (mut a, mut b) = pair(&[with(text("t", "😀好"), json!({"b": [0, 3]}))]);
    assert_eq!(b.shown("t").unwrap()["b"], json!([0, 3]));
    a.did(json!({"op": "splice", "id": "t", "at": 2, "del": 1, "ins": "棒"}));
    b.write("😀好的");
    sync(&mut a, &mut b);
    assert_eq!(a.words("t"), "😀棒的");
}

/// 旧数据或别的程序给的粗体位置落在一个表情中间：字不能坏。
#[test]
fn a_bold_position_inside_an_emoji_leaves_the_text_whole() {
    for bold in [json!([0, 3]), json!([3, 5]), json!([3, 4])] {
        let (mut a, mut b) = pair(&[with(text("t", "好的😀吗"), json!({"b": bold}))]);
        a.write("好的😀吗？");
        b.write("真好的😀吗");
        sync(&mut a, &mut b);
        assert_eq!(a.words("t"), "真好的😀吗？", "{bold}");
        assert_eq!(b.words("t"), "真好的😀吗？", "{bold}");
    }
}

#[test]
fn broken_messages_are_refused_and_change_nothing() {
    let (mut a, mut b) = pair(&[text("t", "买牛奶"), stroke("s", 0.0)]);
    a.write("买牛奶和鸡蛋");
    let good = a.missing(b.board.have());
    let before = content(&b);
    for i in 0..good.len() {
        let mut bad = good.clone();
        bad[i] ^= 0x41;
        assert!(whiteboard_kernel::wire::Changes::unpack(&bad).is_err(), "第 {i} 个字节");
        assert!(whiteboard_kernel::wire::Changes::unpack(&good[..i]).is_err());
    }
    assert_eq!(content(&b), before);
    b.merge(&good);
    assert_eq!(b.words("t"), "买牛奶和鸡蛋");
}

/// 网页发来的是整笔，说明它改之前看到的是什么：只有它真的改了的才算。
#[test]
fn a_page_that_missed_a_change_does_not_put_the_old_one_back() {
    let mut a = Device::new(1, 1000);
    let (old, words) = (stroke("s", 0.0), text("t", "买牛奶"));
    a.did(add(&[old.clone(), words.clone()]));
    let before = json!({"s": old, "t": words});
    let sent = |a: &mut Device, op: Value| a.board.apply("", &op, &before, &mut a.clock, 2000);

    // 别人挪了；它换了颜色
    a.did(update(&[with(stroke("s", 50.0), json!({"w": 6.0}))]));
    sent(&mut a, update(&[with(old.clone(), json!({"color": "#ff0000"}))]));
    let now = a.shown("s").unwrap();
    assert_eq!((&now["color"], &now["w"], &now["p"][0]), (&json!("#ff0000"), &json!(6.0), &json!(50.0)));
    // 它照着旧的位置擦：不能套到新的位置上
    sent(&mut a, update(&[with(old.clone(), json!({"m": [[5.0, 0.0, 0.0, 9.0, 9.0]]}))]));
    assert!(a.shown("s").unwrap()["m"].is_null());
    // 它删掉没见过的样子：留下
    assert!(matches!(sent(&mut a, remove("s")), Receipt::Unchanged { .. }));

    // 一条里有改的、有别人删掉又被它改了的：记成两条，都在
    a.did(remove("t"));
    let both = [with(old, json!({"dev": "pad"})), with(words, json!({"x": "买两盒牛奶"}))];
    let seq = a.board.seq;
    assert!(matches!(sent(&mut a, update(&both)), Receipt::Applied { seq: now, .. } if now == seq + 2));
    assert_eq!(a.words("t"), "买两盒牛奶");
}
