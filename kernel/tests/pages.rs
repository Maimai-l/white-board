//! 文档板的页：两台离线时各加一页都留下，笔迹跟着自己那一页走。
mod common;

use std::collections::{BTreeMap, BTreeSet};

use common::{add, content, remove, stroke, sync, text, update, with, Device};
use serde_json::{json, Value};
use whiteboard_kernel::board::{Board, Receipt};
use whiteboard_kernel::clock::{Clock, Stamp};
use whiteboard_kernel::disk;
use whiteboard_kernel::meta::Meta;
use whiteboard_kernel::pages::Spot;
use whiteboard_kernel::wbz;

const TALL: f64 = 841.89;
const STEP: f64 = TALL + 24.0;

fn spec(count: usize) -> Value {
    let y = |index| (index as f64 * STEP * 100.0).round() / 100.0;
    let layer = |index: usize| {
        json!({"src": format!("/api/doc/b/{index}?w={{w}}"), "x": 0.0, "y": y(index),
        "width": 595.28, "height": TALL, "sheet": true})
    };
    json!({"name": "讲义", "background": {"pattern": "blank"},
        "canvas": {"mode": "fixed", "width": 595.28, "height": y(count) - 24.0},
        "layers": (0..count).map(layer).collect::<Vec<_>>(),
        "data": {"doc": {"type": "pdf", "name": "讲义.pdf", "ext": ".pdf", "pages": vec![[595.28, TALL]; count]}}})
}

fn device(replica: u64, now: u64) -> Device {
    let meta = Meta::create(&spec(2), Stamp::from_ms(1, 1), 0.001).unwrap();
    let mut device = Device { board: Board::new("b", "e".into(), meta), clock: Clock::new(replica), now };
    device.clock.observe(device.board.latest());
    device
}

fn turn(device: &mut Device, action: &str, index: usize) -> Option<()> {
    device.now += 1;
    device.board.edit_pages(action, index, format!("e{}", device.now), &mut device.clock, device.now)
}

fn sources(device: &Device) -> Value {
    let meta = &device.snapshot()["meta"];
    let doc = &meta["data"]["doc"];
    assert_eq!(doc["pages"].as_array().unwrap().len(), meta["layers"].as_array().unwrap().len());
    if doc["src"].is_null() {
        json!([0, 1])
    } else {
        doc["src"].clone()
    }
}

fn at(id: &str, y: f64) -> Value {
    with(stroke(id, 50.0), json!({"p": [50.0, y, 1.0, 60.0, y + 8.0, 1.0]}))
}

fn top(device: &Device, id: &str) -> f64 {
    device.shown(id).unwrap()["p"][1].as_f64().unwrap()
}

fn near(a: f64, b: f64) -> bool {
    (a - b).abs() <= 0.125
}

fn pair() -> (Device, Device) {
    let (mut a, mut b) = (device(2, 1000), device(3, 1000));
    a.did(add(&[at("first", 100.0), at("second", STEP + 100.0)]));
    sync(&mut a, &mut b);
    (a, b)
}

#[test]
fn a_page_each_and_both_are_kept_with_what_was_written_on_them() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    a.did(add(&[at("on-a", STEP + 30.0)]));
    b.now += 50;
    turn(&mut b, "insert-after", 0).unwrap();
    b.did(add(&[at("on-b", STEP + 70.0)]));
    sync(&mut a, &mut b);
    assert_eq!(sources(&a), json!([0, null, null, 1]));
    // 后插的在前
    assert!(near(top(&a, "on-b"), STEP + 70.0) && near(top(&a, "on-a"), 2.0 * STEP + 30.0));
    assert!(near(top(&a, "first"), 100.0) && near(top(&a, "second"), 3.0 * STEP + 100.0));
    let meta = a.snapshot()["meta"].clone();
    assert_eq!(meta["canvas"]["height"], json!(((4.0 * STEP - 24.0) * 100.0).round() / 100.0));
    assert_eq!(meta["layers"][3]["src"], "/api/doc/b/1?w={w}");
    assert!(meta["layers"][1]["src"].is_null() && meta["layers"][1]["sheet"] == true);
}

#[test]
fn moving_a_stroke_and_adding_a_page_before_it_both_count() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-before", 0).unwrap();
    let mut one = b.shown("second").unwrap();
    one["p"] = json!([90.0, STEP + 300.0, 1.0, 99.0, STEP + 308.0, 1.0]);
    b.did(update(&[one]));
    sync(&mut a, &mut b);
    assert!(near(top(&a, "second"), 2.0 * STEP + 300.0));
    assert_eq!(a.shown("second").unwrap()["p"][0], 90.0);
}

#[test]
fn writing_on_a_page_someone_else_deleted_brings_it_back() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    a.did(add(&[at("old", STEP + 10.0)]));
    sync(&mut a, &mut b);
    turn(&mut a, "delete", 1).unwrap();
    assert!(a.shown("old").is_none() && sources(&a) == json!([0, 1]));
    b.did(add(&[at("new", STEP + 40.0)]));
    sync(&mut a, &mut b);
    assert_eq!(sources(&a), json!([0, null, 1]));
    assert!(near(top(&a, "new"), STEP + 40.0) && a.shown("old").is_none());
    // 回来了就是回来了：擦掉那一笔，页还在；重开以后也在
    b.did(remove("new"));
    sync(&mut a, &mut b);
    a.restart(9);
    assert_eq!(sources(&a), json!([0, null, 1]));
    // 都知道了再删，就真的没了
    turn(&mut a, "delete", 1).unwrap();
    sync(&mut a, &mut b);
    assert_eq!(sources(&b), json!([0, 1]));
}

/// 因为别人写过才回来的一页，在上面写过就是要它：写的都挪到别的页上，它还在。
#[test]
fn a_page_that_came_back_stays_after_its_ink_is_moved_away() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    sync(&mut a, &mut b);
    turn(&mut a, "delete", 1).unwrap();
    b.did(add(&[at("new", STEP + 40.0)]));
    sync(&mut a, &mut b);
    a.did(add(&[at("more", STEP + 60.0)]));
    a.did(update(&[at("new", 40.0), at("more", 60.0)]));
    assert_eq!(sources(&a), json!([0, null, 1]));
    sync(&mut a, &mut b);
    assert_eq!(sources(&b), json!([0, null, 1]));
}

/// 照 `layout` 这份版面写的一条操作。
fn on(layout: &str, op: Value) -> Value {
    with(op, json!({"layout": layout}))
}

fn layout(device: &Device) -> String {
    device.snapshot()["layout"].as_str().unwrap().into()
}

/// 断线的网页不知道插过页：它写的、挪的、擦的、改的字，都还在它看到的那一页的那个地方。
#[test]
fn what_a_page_wrote_before_it_heard_of_a_new_page_stays_on_its_page() {
    let mut a = device(2, 1000);
    let words = with(text("t", "旧"), json!({"p": [50.0, STEP + 300.0, 0.0, 250.0, STEP + 340.0, 0.0]}));
    a.did(add(&[at("moved", 100.0), at("rubbed", STEP + 100.0), words.clone()]));
    let old = layout(&a);
    turn(&mut a, "insert-before", 0).unwrap();
    turn(&mut a, "insert-after", 1).unwrap();
    assert_eq!(sources(&a), json!([null, 0, null, 1]));
    a.did(on(&old, add(&[at("new", STEP + 200.0)])));
    a.did(on(&old, update(&[at("moved", STEP + 500.0)])));
    assert!(near(top(&a, "new"), 3.0 * STEP + 200.0) && near(top(&a, "moved"), 3.0 * STEP + 500.0));

    let mask = json!([[6.0, 40.0, STEP + 104.0, 70.0, STEP + 104.0]]);
    let receipt = a.apply(on(&old, json!({"op": "mask", "masks": [{"id": "rubbed", "m": mask}]})));
    let Receipt::Applied { op, .. } = receipt else { panic!("{receipt:?}") };
    let told: Value = serde_json::from_str(&op).unwrap();
    for rubbed in [&told["masks"][0]["m"], &a.shown("rubbed").unwrap()["m"]] {
        assert!(near(rubbed[0][2].as_f64().unwrap(), 3.0 * STEP + 104.0), "{rubbed}");
    }

    // 别人挪过这个框，断线的那台只改了字：两样都在
    let seen = a.shown("t").unwrap();
    a.did(update(&[with(seen, json!({"p": [50.0, 60.0, 0.0, 250.0, 100.0, 0.0]}))]));
    let typed = on(&old, update(&[with(words.clone(), json!({"x": "旧的新字"}))]));
    a.now += 1;
    a.board.apply("", &typed, &json!({"t": words}), &mut a.clock, a.now);
    assert_eq!((a.words("t"), top(&a, "t")), ("旧的新字".into(), 60.0));

    // 名字认不出：照现在的版面收下
    a.did(on("0123456789", add(&[at("odd", 30.0)]))).did(on("01234567", add(&[at("lost", 40.0)])));
    assert!(near(top(&a, "odd"), 30.0) && near(top(&a, "lost"), 40.0));
}

/// 以后的版本才有的种类被擦过：前面插一页，遮罩和它一起往下挪。
#[test]
fn the_mask_of_an_unknown_kind_moves_with_its_page() {
    let mut a = device(2, 1000);
    let mask = json!([[6.0, 40.0, STEP + 104.0, 70.0, STEP + 104.0]]);
    let chart = json!({"tool": "chart", "rows": [1, 2], "m": mask});
    a.did(add(&[with(at("chart", STEP + 100.0), chart)]));
    turn(&mut a, "insert-before", 0).unwrap();
    let shown = a.shown("chart").unwrap();
    assert!(near(top(&a, "chart"), 2.0 * STEP + 100.0));
    assert!(near(shown["m"][0][2].as_f64().unwrap(), 2.0 * STEP + 104.0), "{shown}");
}

/// 断线的网页写在别人已经删掉的一页上：页回来，和两台设备之间一样。网页要重取整块。
#[test]
fn a_page_deleted_in_the_meantime_comes_back_when_written_on() {
    let mut a = device(2, 1000);
    turn(&mut a, "insert-after", 0).unwrap();
    a.did(add(&[at("gone", STEP + 10.0), at("below", 2.0 * STEP + 10.0)]));
    let (old, stale) = (layout(&a), a.shown("gone").unwrap());
    turn(&mut a, "delete", 1).unwrap();
    // 只是擦、只是删，不算写
    let epoch = a.board.epoch.clone();
    a.apply(on(&old, remove("gone")));
    a.apply(on(&old, json!({"op": "mask", "masks": [{"id": "gone", "m": [[6.0, 40.0, STEP, 70.0, STEP]]}]})));
    assert!(sources(&a) == json!([0, 1]) && a.board.epoch == epoch);
    a.did(on(&old, add(&[at("new", STEP + 40.0)])));
    assert!(sources(&a) == json!([0, null, 1]) && a.board.epoch != epoch && layout(&a) == old);
    assert!(near(top(&a, "new"), STEP + 40.0) && near(top(&a, "below"), 2.0 * STEP + 10.0));
    assert!(a.shown("gone").is_none());
    a.restart(9);
    assert_eq!(sources(&a), json!([0, null, 1]));

    // 擦掉以后页又删了，再撤销：照现在的版面，落在接替它的那一页，页不回来
    a.did(remove("new"));
    turn(&mut a, "delete", 1).unwrap();
    a.did(json!({"op": "restore", "strokes": [stale]}));
    assert_eq!((sources(&a), top(&a, "gone")), (json!([0, 1]), stale["p"][1].as_f64().unwrap()));
    a.restart(10);
    assert_eq!(sources(&a), json!([0, 1]));
}

#[test]
fn a_page_after_a_deleted_page_stays_where_it_was() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    sync(&mut a, &mut b);
    turn(&mut b, "insert-after", 1).unwrap();
    b.did(add(&[at("deep", 2.0 * STEP + 5.0)]));
    turn(&mut a, "delete", 1).unwrap();
    sync(&mut a, &mut b);
    assert_eq!(sources(&a), json!([0, null, 1]));
    assert!(near(top(&a, "deep"), STEP + 5.0));
}

#[test]
fn only_added_pages_go_and_the_layout_is_not_changed_from_outside() {
    let (mut a, _) = pair();
    let before = content(&a);
    assert!(turn(&mut a, "delete", 0).is_none() && turn(&mut a, "insert-after", 2).is_none());
    assert!(turn(&mut a, "nonsense", 0).is_none());
    for meta in [json!({"layers": []}), json!({"data": {"doc": null}})] {
        a.apply(json!({"op": "meta", "meta": meta}));
        assert_eq!(content(&a), before);
    }
    let mut plain = Device::new(5, 10);
    assert!(turn(&mut plain, "insert-after", 0).is_none());
}

/// 没挪过的一笔换了颜色，不算挪过：另一台挪的留下。落在页边上、插过页也一样。
#[test]
fn recolouring_does_not_count_as_moving() {
    let (mut a, mut b) = pair();
    a.did(add(&[at("edge", TALL + 6.0), text("box", "字")]));
    let mask = json!([[4.0, 50.123, TALL + 6.0, 55.0, TALL + 8.5]]);
    a.did(json!({"op": "mask", "masks": [{"id": "edge", "m": mask}]}));
    turn(&mut a, "insert-after", 0).unwrap();
    sync(&mut a, &mut b);
    assert_eq!(a.shown("edge").unwrap()["m"], mask);
    let red = |one: Value| with(one, json!({"color": "#ff0000"}));
    a.did(update(&[red(a.shown("edge").unwrap()), red(a.shown("box").unwrap())]));
    let away = |one: Value, y: f64| with(one, json!({"p": [0.0, y, 0.0, 200.0, y + 40.0, 0.0]}));
    b.did(update(&[away(b.shown("edge").unwrap(), 300.0), away(b.shown("box").unwrap(), 300.0)]));
    sync(&mut a, &mut b);
    for id in ["edge", "box"] {
        let one = a.shown(id).unwrap();
        assert_eq!((&one["color"], &one["p"][1]), (&json!("#ff0000"), &json!(300.0)), "{id}");
    }
}

/// 写在最后一页下面的，后来在那里加了一页：只改颜色不算挪到新的那页上，别人先挪的还算数。
#[test]
fn recolouring_ink_that_a_new_page_now_covers_does_not_count_as_moving() {
    let (mut a, mut b) = pair();
    a.did(add(&[at("low", 2.0 * STEP + 100.0)]));
    turn(&mut a, "insert-after", 1).unwrap();
    sync(&mut a, &mut b);
    b.did(update(&[at("low", 300.0)]));
    a.now = b.now + 1000;
    a.did(update(&[with(a.shown("low").unwrap(), json!({"color": "#ff0000"}))]));
    sync(&mut a, &mut b);
    let low = a.shown("low").unwrap();
    assert!(low["color"] == "#ff0000" && near(top(&a, "low"), 300.0), "{low}");
}

#[test]
fn a_file_with_added_pages_goes_out_and_comes_back_the_same() {
    let (mut a, _) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    turn(&mut a, "insert-after", 1).unwrap();
    turn(&mut a, "insert-before", 0).unwrap();
    a.did(add(&[at("deep", 3.0 * STEP + 5.0)]));
    let blob = wbz::export(&a.board);
    let read = |now| wbz::import("b", &blob, "e".into(), now).unwrap();
    let mut one = device(7, 5000);
    one.board = read(1);
    assert_eq!(sources(&one), json!([null, 0, null, null, 1]));
    let shown = |device: &Device| {
        let mut all = device.snapshot();
        all["meta"]["created"].take();
        (all["meta"].take(), all["strokes"].take())
    };
    assert_eq!(shown(&one), shown(&a));
    // 两台各导入一次，还是这几页
    let mut other = device(8, 5000);
    other.board = read(2);
    sync(&mut one, &mut other);
    assert_eq!(shown(&one), shown(&a));
}

#[test]
fn replacing_the_whole_board_can_add_and_drop_pages() {
    let (mut a, mut b) = pair();
    turn(&mut a, "insert-after", 0).unwrap();
    a.did(add(&[at("on", STEP + 10.0)]));
    let with_page = a.snapshot();
    let swap = |device: &mut Device, to: &Value| {
        device.now += 1;
        let strokes = to["strokes"].as_array().unwrap();
        device.board.replace(&to["meta"], strokes, "r".into(), &mut device.clock, device.now).unwrap();
        assert_eq!(device.snapshot()["strokes"], to["strokes"]);
    };
    let without = b.snapshot();
    swap(&mut a, &without);
    assert_eq!(sources(&a), json!([0, 1]));
    swap(&mut a, &with_page);
    assert_eq!(sources(&a), json!([0, null, 1]));
    sync(&mut a, &mut b);
}

/// 乱来：几台随便插页、删页、写、挪、擦、同步、重开，写的时候看到的可能还是以前的版面。最后每一笔没擦过的都在，而且还在它那一页的老地方。
#[test]
fn ink_stays_on_its_page_whatever_happens() {
    let rounds: u64 = std::env::var("WB_KERNEL_ROUNDS").ok().and_then(|one| one.parse().ok()).unwrap_or(1000) / 4;
    (0..rounds).for_each(round);
}

fn round(seed: u64) {
    let mut state = seed;
    let mut below = |n: usize| {
        state = state.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = (state ^ (state >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        ((z ^ (z >> 31)) % n as u64) as usize
    };
    let mut all: Vec<Device> = (0..3).map(|index| device(10 + index, 1000 + 400 * index)).collect();
    // 每一笔最后写在哪一页的哪里；同一笔只由一台挪，免得要在这里再写一遍谁后谁先
    let mut wrote: BTreeMap<String, (String, f64)> = BTreeMap::new();
    let mut erased = BTreeSet::new();
    // 每台的网页看到的版面，不一定跟得上
    let seen = |device: &Device| (layout(device), device.board.layout().unwrap().spots.clone());
    let mut views: Vec<(String, Vec<Spot>)> = all.iter().map(seen).collect();
    for step in 0..10 + below(50) {
        let who = below(3);
        let device = &mut all[who];
        device.now += 1 + below(5) as u64;
        let what = below(10);
        if what > 3 || below(2) == 0 {
            views[who] = seen(device);
        }
        let (name, spots) = &views[who];
        let which = below(spots.len());
        let (spot, inside) = (&spots[which], 20.0 + below(700) as f64);
        match what {
            0..=2 => {
                let id = format!("s{who}-{step}");
                device.did(on(name, add(&[at(&id, ((spot.y + inside) * 8.0).round() / 8.0)])));
                wrote.insert(id, (spot.id.to_string(), inside));
            }
            3 => {
                let mut mine =
                    wrote.keys().filter(|id| id.starts_with(&format!("s{who}-")) && device.shown(id).is_some());
                let Some(id) = mine.next_back().cloned() else { continue };
                if wrote[&id] == (spot.id.to_string(), inside) {
                    continue;
                }
                device.did(on(name, update(&[at(&id, ((spot.y + inside) * 8.0).round() / 8.0)])));
                wrote.insert(id, (spot.id.to_string(), inside));
            }
            4 => {
                let shown = device.snapshot()["strokes"].as_array().unwrap().clone();
                if let Some(one) = shown.get(below(shown.len().max(1))) {
                    device.did(remove(one["id"].as_str().unwrap()));
                    erased.insert(one["id"].as_str().unwrap().to_string());
                }
            }
            5 | 6 => {
                turn(device, ["insert-before", "insert-after"][step % 2], which).unwrap();
            }
            7 => {
                let on: Vec<String> = device.snapshot()["strokes"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|one| one["id"].as_str().unwrap().to_string())
                    .filter(|id| device.board.any(id).unwrap().on() == &*spot.id)
                    .collect();
                assert_eq!(turn(device, "delete", which).is_some(), spot.base.is_none());
                if spot.base.is_none() {
                    erased.extend(on);
                }
            }
            8 => {
                let blob = all[below(3)].missing(&Default::default());
                all[who].merge(&blob);
            }
            _ => {
                let blob = disk::whole(&device.board).0;
                device.board = disk::read(&blob, "again".into()).unwrap().0;
            }
        }
    }
    for _ in 0..2 {
        for (one, other) in [(0, 1), (1, 2), (2, 0)] {
            let blob = all[other].missing(all[one].board.have());
            all[one].merge(&blob);
            let blob = all[one].missing(all[other].board.have());
            all[other].merge(&blob);
        }
    }
    let same = content(&all[0]);
    assert!(all.iter().all(|one| content(one) == same), "第 {seed} 轮：几台不一样");
    let layout = all[0].board.layout().unwrap();
    for (id, (page, inside)) in wrote.iter().filter(|(id, _)| !erased.contains(*id)) {
        assert!(all[0].shown(id).is_some(), "第 {seed} 轮：{id} 不见了");
        let spot = layout.spots.iter().find(|spot| *spot.id == **page);
        let spot = spot.unwrap_or_else(|| panic!("第 {seed} 轮：{id} 那一页 {page} 不见了"));
        assert!(near(top(&all[0], id), spot.y + inside), "第 {seed} 轮：{id} 不在 {page} 的老地方");
    }
}
