//! 图片、行距、以后的版本才有的种类、半个表情。
mod common;

use common::{add, content, remove, sync, text, update, with, Device};
use serde_json::{json, Value};
use whiteboard_kernel::board::Receipt;
use whiteboard_kernel::things::{parse_json, well_formed};
use whiteboard_kernel::wbz;

fn picture() -> Value {
    json!({"id": "pic", "tool": "image", "color": "#000000", "w": 1.0, "p": [10.0, 20.0, 0.0, 210.0, 120.0, 0.0],
        "src": "0123456789abcdef0123456789abcdef01234567", "size": [2000, 1000]})
}

fn chart() -> Value {
    json!({"id": "chart", "tool": "chart", "color": "#112233", "w": 400.5, "p": [5.0, 6.0, 1.0, 50.0, 60.0, 0.0],
        "rows": [[1, 2.5, null], ["甲", false]], "empty": [], "cut": 9, "m": "不是遮罩", "grid": {"on": true}})
}

fn pair(one: Value) -> (Device, Device) {
    let (mut a, mut b) = (Device::new(2, 1000), Device::new(3, 1000));
    a.did(add(&[one]));
    sync(&mut a, &mut b);
    (a, b)
}

/// 收到的字段一个不少（多的只有服务端加的 `n`、`dev`）。
fn kept(device: &Device, sent: &Value) {
    let shown = device.shown(sent["id"].as_str().unwrap()).unwrap();
    for (key, value) in sent.as_object().unwrap() {
        assert_eq!(&shown[key], value, "{key}");
    }
    let extra =
        shown.as_object().unwrap().keys().filter(|key| sent.get(key).is_none() && !["n", "dev"].contains(&&***key));
    assert_eq!(extra.count(), 0, "{shown}");
}

fn refused(op: Value) -> bool {
    matches!(Device::new(2, 1000).apply(op), Receipt::Rejected { .. })
}

#[test]
fn pictures_and_unknown_kinds_keep_every_field() {
    for one in [
        picture(),
        chart(),
        with(picture(), json!({"crop": [500.0, 0.0, 500.0, 0.0], "p": [0.0, 0.0, 0.0, 100.0, 100.0, 0.0]})),
    ] {
        let (mut a, mut b) = pair(one.clone());
        [&mut a, &mut b].into_iter().for_each(|device| {
            device.restart(9);
            kept(device, &one);
        });
    }
}

#[test]
fn one_moves_a_picture_and_the_other_crops_it() {
    let (mut a, mut b) = pair(picture());
    a.did(update(&[with(picture(), json!({"p": [510.0, 20.0, 0.0, 710.0, 120.0, 0.0]}))]));
    b.did(update(&[with(
        picture(),
        json!({"p": [10.0, 20.0, 0.0, 110.0, 120.0, 0.0], "crop": [0.0, 0.0, 1000.0, 0.0]}),
    )]));
    sync(&mut a, &mut b);
    let shown = a.shown("pic").unwrap();
    assert_eq!(
        (&shown["p"], &shown["crop"]),
        (&json!([510.0, 20.0, 0.0, 610.0, 120.0, 0.0]), &json!([0.0, 0.0, 1000.0, 0.0]))
    );
}

#[test]
fn bad_pictures_are_refused() {
    for bad in [
        json!({"src": "../../etc/passwd"}),
        json!({"size": [2000, 1000, 1]}),
        json!({"size": [60000, 1000]}),
        json!({"size": [20000, 20000]}),
        json!({"rot": 4}),
        json!({"rot": true}),
        json!({"rot": 1}),
        json!({"crop": [2000, 0, 0, 0]}),
        json!({"crop": [-1, 0, 0, 0]}),
        json!({"p": [10.0, 20.0, 0.0, 210.0, 220.0, 0.0]}),
        json!({"p": [10.0, 20.0, 0.0]}),
    ] {
        assert!(refused(add(&[with(picture(), bad.clone())])), "{bad}");
    }
}

/// 1.3.3 和更早的页面不认识这两种，挪一下发来的只有笔迹也有的那几项。
#[test]
fn an_old_page_can_move_what_it_does_not_know() {
    for one in [picture(), chart()] {
        let (mut a, _) = pair(one.clone());
        let id = one["id"].as_str().unwrap();
        let moved: Vec<f64> = one["p"]
            .as_array()
            .unwrap()
            .iter()
            .enumerate()
            .map(|(index, value)| value.as_f64().unwrap() + if index % 3 == 0 { 100.0 } else { 0.0 })
            .collect();
        let old = json!({"id": id, "tool": one["tool"], "color": one["color"], "w": 96.0, "p": moved});
        a.did(update(&[old.clone()]));
        kept(&a, &with(one.clone(), json!({"p": moved})));
        // 撤销删除也一样
        a.did(remove(id)).did(json!({"op": "restore", "strokes": [old]}));
        kept(&a, &with(one, json!({"p": moved})));
    }
}

#[test]
fn what_cannot_be_filled_in_is_not_kept_as_a_pen_stroke() {
    let bare = json!({"id": "x", "tool": "chart", "color": "#112233", "w": 2.0, "p": [5.0, 6.0, 0.5]});
    assert!(refused(json!({"op": "restore", "strokes": [bare]})));
    // 新加的没有自己的字段：只是写错了的 tool
    let mut device = Device::new(2, 1000);
    device.did(add(&[bare]));
    assert_eq!(device.shown("x").unwrap()["tool"], "pen");
}

#[test]
fn names_for_the_page_and_things_too_deep_or_too_large_are_not_kept() {
    let mut device = Device::new(2, 1000);
    device.did(add(&[with(chart(), json!({"_box": [1, 2]}))]));
    kept(&device, &chart());
    let nested = |depth: usize| (0..depth).fold(json!(1), |inner, _| json!([inner]));
    assert!(refused(add(&[with(chart(), json!({"deep": nested(32)}))])));
    assert!(!refused(add(&[with(chart(), json!({"deep": nested(31)}))])));
    assert!(refused(add(&[with(chart(), json!({"big": "长".repeat(1_700_000)}))])));
}

#[test]
fn line_spacing_is_kept_and_merged_on_its_own() {
    let (mut a, mut b) = pair(with(text("t", "买牛奶"), json!({"lh": 42.5})));
    assert_eq!(b.shown("t").unwrap()["lh"], 42.5);
    a.write("买两盒牛奶");
    b.did(update(&[with(b.shown("t").unwrap(), json!({"lh": 60}))]));
    sync(&mut a, &mut b);
    assert_eq!((a.words("t").as_str(), &a.shown("t").unwrap()["lh"]), ("买两盒牛奶", &json!(60.0)));
    for bad in [json!(0.5), json!(20001), json!("宽"), Value::Null] {
        a.did(update(&[with(a.shown("t").unwrap(), json!({"lh": 30}))]));
        a.did(update(&[with(a.shown("t").unwrap(), json!({"lh": bad}))]));
        assert!(a.shown("t").unwrap()["lh"].is_null());
    }
}

#[test]
fn half_an_emoji_does_not_spoil_the_rest() {
    let cases = [
        (r#"{"x":"a\ud83db"}"#, r#"{"x":"a\ufffdb"}"#),
        (r#"["\ude00\ud83d\ude00\ud83d"]"#, r#"["\ufffd\ud83d\ude00\ufffd"]"#),
        (r#"["\\ud83d","字\\\ud83d"]"#, r#"["\\ud83d","字\\\ufffd"]"#),
        (r#"["\ud83d\ud83d\ude00"]"#, r#"["\ufffd\ud83d\ude00"]"#),
    ];
    for (given, wanted) in cases {
        assert_eq!(well_formed(given), wanted);
        assert_eq!(parse_json(given).unwrap(), serde_json::from_str::<Value>(wanted).unwrap());
    }
}

/// 只读得到更早版本的应用要只读打开，不能存坏。
#[test]
fn a_file_says_which_version_can_read_it() {
    for (one, version) in [(picture(), 4), (chart(), 5), (text("t", "字"), 3)] {
        let (a, _) = pair(one.clone());
        let blob = wbz::export(&a.board);
        let mut plain = String::new();
        std::io::Read::read_to_string(&mut flate2::read::ZlibDecoder::new(&blob[..]), &mut plain).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&plain).unwrap()["v"], version);
        let read = wbz::import("b", &blob, "e".into(), 1);
        assert_eq!(read.is_ok(), version < 5);
        if let Ok(board) = read {
            let again = Device { board, clock: whiteboard_kernel::clock::Clock::new(5), now: 9 };
            assert_eq!(content(&again).1, content(&a).1);
        }
    }
}
