//! 在 iPad 上导出 PDF：把系统画好的笔迹拼到原件的页面上。
//!
//! 原件不经过 PDFKit：它一存就改写整份文件，表单域会丢（docs/backlog/032「在 iPad 上导出 PDF」）。做法和 Mac 上的
//! whiteboard/docs.py、annots.py 一样：
//! - 每页的笔迹是一个 Form XObject，接在原来的内容后面，按旋转和页面框摆正。原来的内容不改，画完没有还原坐标系的包起来；
//! - 阅读器总是把批注画在页面内容上面。笔迹碰到的批注（和叠在它们下面的）画进页面，再画笔迹；别的一点不动；
//! - 只导出几页时，不留别的页的内容：目录、指到别的页的链接、那些页上的表单域都不带。

use std::collections::{HashMap, HashSet};

use lopdf::content::Content;
use lopdf::{dictionary, Dictionary, Document, Object, ObjectId, Stream};
use serde::Deserialize;

/// 导出的一页。
#[derive(Deserialize)]
pub struct Page {
    /// 原件的第几页，从 0 数；没有就是一张新纸，整页都在画好的那一份里
    source: Option<usize>,
    /// 画好的那一份的第几页；没写字的没有
    drawn: Option<usize>,
    /// 笔迹走过哪里：`[半径, x, y, x, y, …]`，从页面左上角算起，y 向下
    #[serde(default)]
    ink: Vec<Vec<f64>>,
}

type Matrix = [f64; 6];
type Rect = [f64; 4]; // 左下角和右上角，已经理顺

const INHERITED: [&[u8]; 4] = [b"Resources", b"MediaBox", b"CropBox", b"Rotate"];
/// 页面没写大小、或者写得不能用时的大小：Letter，和 pdfium 一样
const LETTER: Rect = [0.0, 0.0, 612.0, 792.0];
/// 会盖住页面内容的批注（annots.py 的 _BAKED）。便笺、附件、链接要能点开，不处理
const COVERING: [&[u8]; 15] = [
    b"FreeText",
    b"Square",
    b"Circle",
    b"Line",
    b"Polygon",
    b"PolyLine",
    b"Highlight",
    b"Underline",
    b"StrikeOut",
    b"Squiggly",
    b"Stamp",
    b"Ink",
    b"Caret",
    b"Watermark",
    b"Widget",
];
const HIDDEN: i64 = 2;
const INVISIBLE: i64 = 1;
const NO_ROTATE: i64 = 16;
const NO_VIEW: i64 = 32;
/// 两个批注叠得比这窄（pt）不算叠着：表格里相邻的表单域常常压着一条边
const HAIRLINE: f64 = 1.0;

/// `original` 的这几页，加上 `drawn`（系统画的 PDF）里的笔迹。读不了原件时说明原因，外面换一种办法导出。
pub fn export(original: &[u8], drawn: &[u8], pages: &[Page]) -> Result<Vec<u8>, String> {
    let broken = |exc: lopdf::Error| format!("原件读不了：{exc}");
    let mut doc = Document::load_mem(original).map_err(broken)?;
    one_number_one_object(&mut doc);
    let had = pages_of(&doc);
    let sheets = take_in(&mut doc, drawn).map_err(|exc| format!("画好的那一份读不了：{exc}"))?;
    let mut out = Out { doc, shown: Vec::new(), on_pages: HashMap::new() };
    let mut used = HashSet::new();
    for page in pages {
        let sheet = page.drawn.map(|at| sheets.get(at).copied().ok_or("画好的那一份少了几页")).transpose()?;
        let Some(source) = page.source else {
            let sheet = sheet.ok_or("空白页没有画")?;
            out.settle(sheet);
            out.shown.push(sheet);
            continue;
        };
        let mut id = *had.get(source).ok_or_else(|| format!("原件没有第 {} 页", source + 1))?;
        out.settle(id);
        if !used.insert(id) {
            id = out.again(id);
        }
        out.shown.push(id);
        if let Some(sheet) = sheet {
            out.settle(sheet);
        }
    }
    let every: HashSet<ObjectId> = out.shown.iter().chain(&had).copied().collect();
    for id in every {
        for annot in out.annots_of(id).into_iter().collect::<HashSet<_>>() {
            *out.on_pages.entry(annot).or_default() += 1;
        }
    }
    // 先都登记好再画：同一页用了几次时，另抄的是没画过的
    for (at, page) in pages.iter().enumerate() {
        if let (Some(_), Some(sheet)) = (page.source, page.drawn) {
            out.stamp(out.shown[at], sheets[sheet], &page.ink).map_err(broken)?;
        }
    }
    if out.shown != had {
        out.rebuild(&had).map_err(broken)?;
    }
    out.doc.prune_objects();
    let mut bytes = Vec::new();
    out.doc.save_to(&mut bytes).map_err(|exc| format!("写不出来：{exc}"))?;
    Ok(bytes)
}

/// 原件的各页。有 /Kids 的就是中间一层，不看写的是什么类型，和屏幕上一样：有的文件漏写，照类型认会数错页。
fn pages_of(doc: &Document) -> Vec<ObjectId> {
    let top = doc.catalog().and_then(|root| root.get(b"Pages")).and_then(Object::as_reference);
    let (mut waiting, mut seen, mut pages) = (Vec::from_iter(top.ok()), HashSet::new(), Vec::new());
    while let Some(id) = waiting.pop() {
        let Ok(node) = doc.get_dictionary(id) else { continue };
        let kids = node.get(b"Kids").and_then(|all| doc.dereference(all)).and_then(|(_, all)| all.as_array());
        match kids {
            Ok(kids) if seen.insert(id) => waiting.extend(kids.iter().rev().filter_map(|one| one.as_reference().ok())),
            Ok(_) => {}
            Err(_) => pages.push(id),
        }
    }
    pages
}

/// 一个编号就是一个对象，不看引用里写的是第几代，和 pdfium 一样：有的文件写错，有的留着旧的引用。
fn one_number_one_object(doc: &mut Document) {
    let objects = std::mem::take(&mut doc.objects); // 小的在前，同一个编号留下最后一代
    doc.objects = objects.into_iter().map(|((number, _), object)| ((number, 0), object)).collect();
    doc.objects.values_mut().for_each(settled);
    doc.trailer.iter_mut().for_each(|(_, object)| settled(object));
}

fn settled(object: &mut Object) {
    match object {
        Object::Reference(id) => id.1 = 0,
        Object::Array(all) => all.iter_mut().for_each(settled),
        Object::Dictionary(dict) => dict.iter_mut().for_each(|(_, one)| settled(one)),
        Object::Stream(stream) => stream.dict.iter_mut().for_each(|(_, one)| settled(one)),
        _ => {}
    }
}

/// 把画好的那一份里的东西都搬进来，返回它的各页。
fn take_in(doc: &mut Document, drawn: &[u8]) -> Result<Vec<ObjectId>, lopdf::Error> {
    let mut other = Document::load_mem(drawn)?;
    other.renumber_objects_with(doc.max_id + 1);
    let sheets = other.page_iter().collect();
    doc.max_id = other.max_id;
    doc.objects.extend(other.objects);
    if other.version > doc.version {
        doc.version = other.version;
    }
    Ok(sheets)
}

struct Out {
    doc: Document,
    /// 导出的各页，照顺序
    shown: Vec<ObjectId>,
    /// 每个批注登记在几页上
    on_pages: HashMap<ObjectId, usize>,
}

impl Out {
    fn follow<'a>(&'a self, object: &'a Object) -> &'a Object {
        self.doc.dereference(object).map_or(&Object::Null, |(_, object)| object)
    }

    /// 字典里的一项，指向别处的跟过去；没有、写成 null 的是 None。
    fn get<'a>(&'a self, dict: &'a Dictionary, key: &[u8]) -> Option<&'a Object> {
        dict.get(key).ok().map(|value| self.follow(value)).filter(|value| !value.is_null())
    }

    fn dict_of<'a>(&'a self, object: &'a Object) -> Option<&'a Dictionary> {
        match self.follow(object) {
            Object::Dictionary(dict) => Some(dict),
            Object::Stream(stream) => Some(&stream.dict),
            _ => None,
        }
    }

    fn sub<'a>(&'a self, dict: &'a Dictionary, key: &[u8]) -> Option<&'a Dictionary> {
        self.dict_of(dict.get(key).ok()?)
    }

    fn page(&self, id: ObjectId) -> &Dictionary {
        static NONE: std::sync::LazyLock<Dictionary> = std::sync::LazyLock::new(Dictionary::new);
        self.doc.get_dictionary(id).unwrap_or(&NONE)
    }

    fn numbers(&self, object: &Object) -> Vec<f64> {
        let number = |one: &Object| self.follow(one).as_float_f64().ok().filter(|one| one.is_finite()).unwrap_or(0.0);
        self.follow(object).as_array().map(|all| all.iter().map(number).collect()).unwrap_or_default()
    }

    /// 从上级页面继承的几样抄到这一页自己身上：换了上级也还在。
    fn settle(&mut self, id: ObjectId) {
        for key in INHERITED {
            let mut at = Some(id);
            let mut found = None;
            for _ in 0..32 {
                let Some(node) = at.and_then(|at| self.doc.get_dictionary(at).ok()) else { break };
                if self.get(node, key).is_some() {
                    found = node.get(key).ok().cloned();
                    break;
                }
                at = node.get(b"Parent").and_then(Object::as_reference).ok();
            }
            if let (Some(found), Ok(page)) = (found, self.doc.get_dictionary_mut(id)) {
                page.set(key, found);
            }
        }
    }

    /// 同一页又用了一次：另抄一份，批注也各是各的。
    fn again(&mut self, id: ObjectId) -> ObjectId {
        let mut page = self.page(id).clone();
        let copy = self.doc.new_object_id();
        let annots: Vec<Object> =
            page.get(b"Annots").ok().and_then(|all| self.follow(all).as_array().ok()).cloned().unwrap_or_default();
        let annots: Vec<Object> = annots
            .iter()
            .filter_map(|one| {
                let mut annot = self.dict_of(one)?.clone();
                annot.set("P", copy);
                Some(self.doc.add_object(annot).into())
            })
            .collect();
        if !annots.is_empty() {
            page.set("Annots", annots);
        }
        self.doc.set_object(copy, page);
        copy
    }

    // -------------------------------------------------------- 页面框

    fn rect(&self, value: Option<&Object>) -> Option<Rect> {
        let v = self.numbers(value?);
        let [a, b, c, d] = v[..] else { return None };
        let rect = [a.min(c), b.min(d), a.max(c), b.max(d)];
        (rect[2] > rect[0] && rect[3] > rect[1]).then_some(rect)
    }

    /// 屏幕上看到的是页面的哪一块，规则和 inkpdf.py 的 page_box 一样。
    fn shown_box(&self, page: &Dictionary) -> Rect {
        let media = self.rect(page.get(b"MediaBox").ok()).unwrap_or(LETTER);
        let crop = self.rect(page.get(b"CropBox").ok()).unwrap_or(media);
        let both = [media[0].max(crop[0]), media[1].max(crop[1]), media[2].min(crop[2]), media[3].min(crop[3])];
        let usable = |b: &Rect| (0.01..1e6).contains(&(b[2] - b[0])) && (0.01..1e6).contains(&(b[3] - b[1]));
        [both, media].into_iter().find(usable).unwrap_or(LETTER)
    }

    /// 页面上看到的坐标（左上角算起，y 向下）→ PDF 的坐标，和看到的宽、高。
    fn geometry(&self, page: &Dictionary) -> (Matrix, f64, f64) {
        let [left, bottom, right, top] = self.shown_box(page);
        let (w, h) = (right - left, top - bottom);
        let turn = self.get(page, b"Rotate").and_then(|one| one.as_float_f64().ok()).unwrap_or(0.0);
        match (turn as i64 / 90).rem_euclid(4) {
            1 => ([0.0, 1.0, 1.0, 0.0, left, bottom], h, w),
            2 => ([-1.0, 0.0, 0.0, 1.0, left + w, bottom], w, h),
            3 => ([0.0, -1.0, -1.0, 0.0, left + w, bottom + h], h, w),
            _ => ([1.0, 0.0, 0.0, -1.0, left, bottom + h], w, h),
        }
    }

    // -------------------------------------------------------- 画笔迹

    fn stamp(&mut self, id: ObjectId, sheet: ObjectId, ink: &[Vec<f64>]) -> Result<(), lopdf::Error> {
        let page = self.page(id).clone();
        let (matrix, wide, high) = self.geometry(&page);
        let drawn = self.page(sheet).clone();
        let area = self.rect(drawn.get(b"MediaBox").ok()).unwrap_or(LETTER);
        // 画的时候左下角是原点、y 向上。两边认的页面大小差一点点时，拉到一样大
        let (sx, sy) = (wide / (area[2] - area[0]), high / (area[3] - area[1]));
        let place = times([sx, 0.0, 0.0, -sy, -area[0] * sx, high + area[1] * sy], matrix);
        let look = dictionary! {
            "Type" => "XObject",
            "Subtype" => "Form",
            "BBox" => area.iter().map(|one| Object::from(*one as f32)).collect::<Vec<_>>(),
            "Resources" => drawn.get(b"Resources").cloned().unwrap_or_else(|_| Dictionary::new().into()),
        };
        let look = self.add_stream(look, self.doc.get_page_content(sheet));

        let mut resources = self.sub(&page, b"Resources").cloned().unwrap_or_default();
        let mut objects = self.sub(&resources, b"XObject").cloned().unwrap_or_default();
        let mut after = String::new();
        for (form, at) in self.bake(id, matrix, ink) {
            let name = named(&mut objects, "WBan", form);
            after += &format!("q {} cm /{name} Do Q\n", numbers(&at));
        }
        after += &format!("q {} cm /{} Do Q\n", numbers(&place), named(&mut objects, "WBink", look));

        let old: Vec<ObjectId> = self.doc.get_page_contents(id);
        let old: Vec<ObjectId> =
            old.into_iter().filter(|one| matches!(self.doc.get_object(*one), Ok(Object::Stream(_)))).collect();
        let content = self.whole_content(&old);
        let open = content.as_deref().map_or(Some(0), left_open);
        let mut contents: Vec<Object> = Vec::new();
        match (open, content) {
            (None, Some(content)) => {
                // 内容写得不规范，画到最后停在哪里说不准：装进一个 Form，出来时坐标系一定是还原的
                let whole = self.shown_box(&page);
                let form = dictionary! {
                    "Type" => "XObject",
                    "Subtype" => "Form",
                    "BBox" => whole.iter().map(|one| Object::from(*one as f32)).collect::<Vec<_>>(),
                    "Resources" => page.get(b"Resources").cloned().unwrap_or_else(|_| Dictionary::new().into()),
                };
                let form = self.add_stream(form, content);
                after = format!("q /{} Do Q\n{after}", named(&mut objects, "WBpage", form));
            }
            (open, _) => {
                contents.push(self.add_stream(Dictionary::new(), b"q\n".to_vec()).into());
                contents.extend(old.into_iter().map(Object::from));
                after = format!("\n{}{after}", "Q\n".repeat(open.unwrap_or(0) + 1));
            }
        }
        contents.push(self.add_stream(Dictionary::new(), after.into_bytes()).into());
        resources.set("XObject", objects);
        let shown = self.shown_box(&page);
        let written = self.rect(page.get(b"CropBox").ok()).or_else(|| self.rect(page.get(b"MediaBox").ok()));
        let page = self.doc.get_dictionary_mut(id)?;
        page.set("Contents", contents);
        page.set("Resources", resources);
        if written
            .is_none_or(|one| one[2] <= shown[0] || one[0] >= shown[2] || one[3] <= shown[1] || one[1] >= shown[3])
        {
            // 照原样写出去，别的阅读器里这一页可能是空的：写成屏幕上看到的那一块
            let whole: Vec<Object> = shown.iter().map(|one| Object::from(*one as f32)).collect();
            page.set("MediaBox", whole.clone());
            page.set("CropBox", whole);
        }
        Ok(())
    }

    fn add_stream(&mut self, dict: Dictionary, content: Vec<u8>) -> ObjectId {
        let mut stream = Stream::new(dict, content);
        if let Err(exc) = stream.compress() {
            eprintln!("pdf::add_stream：压不了，照原样写：{exc}");
        }
        self.doc.add_object(stream)
    }

    /// 这几段内容接在一起；有一段解不开就是 None。
    fn whole_content(&self, streams: &[ObjectId]) -> Option<Vec<u8>> {
        let mut all = Vec::new();
        for id in streams {
            let Ok(Object::Stream(stream)) = self.doc.get_object(*id) else { continue };
            all.extend(stream.get_plain_content().ok()?);
            all.push(b'\n');
        }
        Some(all)
    }

    // -------------------------------------------------------- 笔迹下面的批注

    /// 笔迹碰到的批注（和叠在它们下面的）不再当批注画：返回它们的外观和画在哪里，照原来的先后。
    fn bake(&mut self, id: ObjectId, matrix: Matrix, ink: &[Vec<f64>]) -> Vec<(ObjectId, Matrix)> {
        let page = self.page(id).clone();
        let turned = self.get(&page, b"Rotate").and_then(|one| one.as_i64().ok()).unwrap_or(0) % 360 != 0;
        let mut items: Vec<Object> =
            page.get(b"Annots").ok().and_then(|all| self.follow(all).as_array().ok()).cloned().unwrap_or_default();
        let back = inverse(matrix);
        let found: Vec<Annot> =
            items.iter().enumerate().filter_map(|(at, one)| self.annot(at, one, turned, back)).collect();
        let mut chosen: Vec<&Annot> = Vec::new();
        // 从最上面往下看：碰到了，或者和上面已经要画的叠着
        let mut order: Vec<&Annot> = found.iter().collect();
        order.sort_by_key(|one| std::cmp::Reverse((one.widget, one.at)));
        for one in order {
            let touched = ink.iter().any(|line| crosses(line, one.shown));
            if touched || chosen.iter().any(|other| other.look.is_some() && stacked(one.shown, other.shown)) {
                chosen.push(one);
            }
        }
        if chosen.is_empty() {
            return Vec::new();
        }
        let answered: HashSet<ObjectId> =
            items.iter().filter_map(|one| self.dict_of(one)?.get(b"IRT").and_then(Object::as_reference).ok()).collect();
        let mut out = Vec::new();
        for one in chosen.iter().rev() {
            // 直接写在名单里的，和别的页也用着的，另起一个
            let own = items[one.at].as_reference().ok().filter(|own| self.on_pages.get(own).is_none_or(|n| *n < 2));
            let place = own.unwrap_or_else(|| {
                let copy = self.dict_of(&items[one.at]).cloned().unwrap_or_default();
                self.doc.add_object(copy)
            });
            items[one.at] = place.into();
            self.silence(place, answered.contains(&place));
            if let Some(look) = one.look {
                out.push((self.as_form(look, &page), one.place));
            }
        }
        if let Ok(page) = self.doc.get_dictionary_mut(id) {
            page.set("Annots", items);
        }
        out
    }

    /// 屏幕上画着、又能画进页面的批注。
    fn annot(&self, at: usize, one: &Object, turned: bool, back: Matrix) -> Option<Annot> {
        let item = self.dict_of(one)?;
        let kind = self.get(item, b"Subtype")?.as_name().ok()?;
        let flags = self.get(item, b"F").and_then(|one| one.as_i64().ok()).unwrap_or(0);
        let widget = kind == b"Widget";
        if !COVERING.contains(&kind)
            || flags & (HIDDEN | NO_VIEW) != 0
            || (flags & NO_ROTATE != 0 && turned)
            || self.get(item, b"OC").is_some()
        {
            return None;
        }
        if widget && self.redrawn_by_reader() {
            return None; // 阅读器按填的值现画，文件里的外观是旧的。导出以后核对时会看出来，整页重画
        }
        let rect = self.rect(item.get(b"Rect").ok())?;
        let shown = bounds(rect, back);
        let Some((look, form)) = self.look(item) else {
            // 屏幕上不画的勾选框，有的阅读器照样画，盖住笔迹：隐藏就行
            let hide = widget && self.sub(item, b"AP").is_some() && shown.iter().all(|one| one.is_finite());
            return hide.then_some(Annot { at, widget, look: None, place: back, shown });
        };
        let area = self.rect(form.dict.get(b"BBox").ok())?;
        let own = form.dict.get(b"Matrix").map(|one| self.numbers(one)).ok().and_then(|one| one.try_into().ok());
        let turned = bounds(area, own.unwrap_or([1.0, 0.0, 0.0, 1.0, 0.0, 0.0]));
        // 规范 12.5.5：外观的框经过它自己的矩阵以后，拉到正好盖满 /Rect
        let (a, d) = ((rect[2] - rect[0]) / (turned[2] - turned[0]), (rect[3] - rect[1]) / (turned[3] - turned[1]));
        let place = [a, 0.0, 0.0, d, rect[0] - turned[0] * a, rect[1] - turned[1] * d];
        let look = (!widget || self.seen(item, flags)).then_some(look);
        place.iter().chain(&shown).all(|one| one.is_finite()).then_some(Annot { at, widget, look, place, shown })
    }

    /// 现在的外观：有几种的，看 /AS 写的是哪一种。
    fn look(&self, item: &Dictionary) -> Option<(ObjectId, &Stream)> {
        let mut look = self.sub(item, b"AP")?.get(b"N").ok()?;
        if !matches!(self.follow(look), Object::Stream(_)) {
            let state = self.get(item, b"AS")?.as_name().ok()?;
            look = self.dict_of(look)?.get(state).ok()?;
        }
        let look = look.as_reference().ok()?;
        Some((look, self.doc.get_object(look).ok()?.as_stream().ok()?))
    }

    /// 有外观的表单域，屏幕上画不画（annots.py 的 _seen）。
    fn seen(&self, item: &Dictionary, flags: i64) -> bool {
        let Some(kind) = self.inherited(item, b"FT").filter(|_| self.form().is_some()) else { return false };
        let kind = kind.as_name().unwrap_or_default();
        if kind != b"Sig" && flags & INVISIBLE != 0 {
            return false;
        }
        let push = self.inherited(item, b"Ff").and_then(|one| one.as_i64().ok()).unwrap_or(0) & (1 << 16) != 0;
        // 勾选框、单选：只看 /AS 写的状态，没写或者没有这种外观就不画
        let states = self.sub(item, b"AP").and_then(|all| self.get(all, b"N"));
        kind != b"Btn" || push || matches!(states, Some(Object::Dictionary(_)))
    }

    /// 表单域的一项，自己没写就看上级的。
    fn inherited<'a>(&'a self, item: &'a Dictionary, key: &[u8]) -> Option<&'a Object> {
        let mut item = item;
        for _ in 0..32 {
            if let Some(value) = self.get(item, key) {
                return Some(value);
            }
            item = self.sub(item, b"Parent")?;
        }
        None
    }

    fn form(&self) -> Option<&Dictionary> {
        self.sub(self.doc.catalog().ok()?, b"AcroForm")
    }

    fn redrawn_by_reader(&self) -> bool {
        self.form()
            .and_then(|form| self.get(form, b"NeedAppearances"))
            .is_some_and(|flag| flag.as_bool().unwrap_or(false))
    }

    /// 批注的外观当成 Form 用：有的文件漏写了类型，当外观时没关系，用 Do 画就不认了。
    fn as_form(&mut self, look: ObjectId, page: &Dictionary) -> ObjectId {
        let resources = page.get(b"Resources").cloned().ok();
        if let Ok(Object::Stream(form)) = self.doc.get_object_mut(look) {
            form.dict.set("Subtype", "Form");
            if form.dict.get(b"Resources").map_or(true, Object::is_null) {
                if let Some(resources) = resources {
                    form.dict.set("Resources", resources);
                }
            }
        }
        look
    }

    /// 批注留着，不再画出来：外观换成空的，再隐藏。只做一样时，macOS 的「预览」照样会画（annots.py 的 _silence）。
    fn silence(&mut self, id: ObjectId, answered: bool) {
        let empty = dictionary! {
            "Type" => "XObject",
            "Subtype" => "Form",
            "BBox" => vec![0.into(), 0.into(), 1.into(), 1.into()],
            "Resources" => Dictionary::new(),
        };
        let empty = self.doc.add_object(Stream::new(empty, Vec::new()));
        let item = self.page(id).clone();
        let kind = self.get(&item, b"Subtype").and_then(|one| one.as_name().ok()).unwrap_or_default();
        // 有人在上面附了话的不隐藏，还点得开
        let said = self.get(&item, b"Contents").and_then(|one| one.as_str().ok());
        let said = said.is_some_and(|one| one.iter().any(|byte| !byte.is_ascii_whitespace()));
        let keep = answered || (said && ![&b"Widget"[..], b"FreeText", b"Watermark"].contains(&kind));
        let look = match self.sub(&item, b"AP").and_then(|all| self.get(all, b"N")) {
            // 勾选框的状态名就写在这里，留着，填的数据才说得清
            Some(Object::Dictionary(states)) => {
                Object::Dictionary(states.iter().map(|(name, _)| (name.clone(), Object::from(empty))).collect())
            }
            _ => empty.into(),
        };
        let flags = self.get(&item, b"F").and_then(|one| one.as_i64().ok()).unwrap_or(0);
        let popup = item.get(b"Popup").and_then(Object::as_reference).ok().filter(|_| !keep);
        if let Ok(item) = self.doc.get_dictionary_mut(id) {
            item.set("AP", dictionary! { "N" => look });
            if !keep {
                item.set("F", flags | HIDDEN);
            }
        }
        if let Some(popup) = popup.and_then(|popup| self.doc.get_dictionary_mut(popup).ok()) {
            popup.set("F", HIDDEN);
        }
    }

    // -------------------------------------------------------- 只要几页、换了顺序

    /// 只有 `shown` 这几页的文件。别的页的内容一点不留：目录另写一份，大纲、文档信息这些管整份文件的都不带。
    fn rebuild(&mut self, had: &[ObjectId]) -> Result<(), lopdf::Error> {
        let kept: HashSet<ObjectId> = self.shown.iter().copied().collect();
        let gone: Vec<ObjectId> = had.iter().copied().filter(|one| !kept.contains(one)).collect();
        self.point_links(had);
        let form = self.trim_fields(&gone);
        for (place, names) in Drawn::spare(self, form)? {
            self.forget(&place, &names);
        }
        let mut root = Dictionary::new();
        root.set("Type", "Catalog");
        if let Some(form) = form {
            root.set("AcroForm", form);
        }
        let kids: Vec<Object> = self.shown.iter().map(|one| Object::from(*one)).collect();
        let tree = dictionary! { "Type" => "Pages", "Count" => kids.len() as i64, "Kids" => kids };
        let tree = self.doc.add_object(tree);
        root.set("Pages", tree);
        for id in self.shown.clone() {
            let page = self.doc.get_dictionary_mut(id)?;
            page.set("Parent", tree);
            for key in [&b"PieceInfo"[..], b"B", b"DPart", b"PresSteps", b"StructParents"] {
                page.remove(key);
            }
        }
        let used = self.leave_the_rest(tree);
        if let Some(layers) = self.layers(&used) {
            root.set("OCProperties", layers);
        }
        let root = self.doc.add_object(root);
        self.doc.trailer.set("Root", root);
        self.doc.trailer.remove(b"Info");
        Ok(())
    }

    /// 从这几页往下走一遍：还指得到的别的页、结构树一类的删掉。返回用到的对象。
    fn leave_the_rest(&mut self, tree: ObjectId) -> HashSet<ObjectId> {
        const WHOLE: [&[u8]; 6] = [b"Page", b"Pages", b"Catalog", b"StructTreeRoot", b"StructElem", b"Outlines"];
        let mut seen: HashSet<ObjectId> = self.shown.iter().copied().chain([tree]).collect();
        let mut drop = Vec::new();
        let mut waiting: Vec<&Object> = self.shown.iter().filter_map(|id| self.doc.objects.get(id)).collect();
        while let Some(object) = waiting.pop() {
            match object {
                Object::Array(all) => waiting.extend(all),
                Object::Dictionary(dict) => waiting.extend(dict.iter().map(|(_, one)| one)),
                Object::Stream(stream) => waiting.extend(stream.dict.iter().map(|(_, one)| one)),
                Object::Reference(id) if seen.insert(*id) => {
                    let Ok(object) = self.doc.get_object(*id) else { continue };
                    let whole = object.as_dict().is_ok_and(|dict| {
                        // 有的页没有写类型；批注也有 /Contents，那是文字
                        let kind = self.get(dict, b"Type").and_then(|one| one.as_name().ok());
                        let content = self.get(dict, b"Contents");
                        kind.is_some_and(|kind| WHOLE.contains(&kind))
                            || content.is_some_and(|one| matches!(one, Object::Array(_) | Object::Stream(_)))
                    });
                    if whole {
                        drop.push(*id);
                    } else {
                        waiting.push(object);
                    }
                }
                _ => {}
            }
        }
        for id in drop {
            self.doc.objects.remove(&id);
            seen.remove(&id);
        }
        seen
    }

    /// 图层的开关写在目录里，不带上，屏幕上藏着的图层就显示出来。只带用到的，名单和分组名不带。
    fn layers(&self, used: &HashSet<ObjectId>) -> Option<Dictionary> {
        let old = self.sub(self.doc.catalog().ok()?, b"OCProperties")?;
        let ours = |dict: &Dictionary, key: &[u8]| -> Vec<Object> {
            let all = self.get(dict, key).and_then(|all| all.as_array().ok());
            let ours = |one: &&Object| one.as_reference().is_ok_and(|id| used.contains(&id));
            all.into_iter().flatten().filter(ours).cloned().collect()
        };
        let groups = ours(old, b"OCGs");
        if groups.is_empty() {
            return None;
        }
        let mut shown = Dictionary::new();
        if let Some(old) = self.sub(old, b"D") {
            if let Some(base) = self.get(old, b"BaseState") {
                shown.set("BaseState", base.clone());
            }
            shown.set("ON", ours(old, b"ON"));
            shown.set("OFF", ours(old, b"OFF"));
            let uses = self.get(old, b"AS").and_then(|all| all.as_array().ok()).into_iter().flatten();
            let uses = uses.filter_map(|one| {
                let mut one = self.dict_of(one)?.clone();
                let groups = ours(&one, b"OCGs");
                one.set("OCGs", groups);
                Some(Object::from(one))
            });
            shown.set("AS", uses.collect::<Vec<_>>());
        }
        Some(dictionary! { "OCGs" => groups, "D" => shown })
    }

    /// 页上的链接：指到这几页的指对新的位置，指到别的页的去掉目标。网址不动。
    fn point_links(&mut self, had: &[ObjectId]) {
        for id in self.shown.clone() {
            for annot in self.annots_of(id) {
                let Ok(item) = self.doc.get_dictionary(annot) else { continue };
                let mut item = item.clone();
                let mut changed = false;
                if let Some(place) = self.get(&item, b"Dest").cloned() {
                    changed = true;
                    match self.place(&place, had) {
                        Some(place) => item.set("Dest", place),
                        None => drop(item.remove(b"Dest")),
                    }
                }
                for key in [&b"A"[..], b"PA"] {
                    let Some(action) = self.sub(&item, key).cloned() else { continue };
                    let kind = self.get(&action, b"S").and_then(|one| one.as_name().ok()).unwrap_or_default().to_vec();
                    if kind == b"GoTo" {
                        changed = true;
                        let place = self.get(&action, b"D").and_then(|place| self.place(place, had));
                        match place {
                            Some(place) => item.set(key, dictionary! { "S" => "GoTo", "D" => place }),
                            None => drop(item.remove(key)),
                        }
                    } else if action.has(b"Next") {
                        changed = true;
                        let mut action = action;
                        action.remove(b"Next"); // 接着做的动作可能又指到别的页
                        item.set(key, action);
                    }
                }
                // 别的事件要做的动作：脚本、跳转，指的都是原来那份文件
                changed |= item.remove(b"AA").is_some();
                if changed {
                    self.doc.set_object(annot, item);
                }
            }
            if let Ok(page) = self.doc.get_dictionary_mut(id) {
                page.remove(b"AA");
            }
        }
    }

    /// 一个跳转的目标指到这几页里的哪一页；不在里面是 None。
    fn place(&self, place: &Object, had: &[ObjectId]) -> Option<Vec<Object>> {
        let mut place = self.follow(place);
        if let Object::Name(name) | Object::String(name, _) = place {
            place = self.named_place(name)?;
        }
        if let Object::Dictionary(dict) = place {
            place = self.get(dict, b"D")?;
        }
        let mut place = place.as_array().ok()?.clone();
        let page = match place.first()? {
            Object::Reference(id) => *id,
            Object::Integer(at) => *had.get(usize::try_from(*at).ok()?)?,
            _ => return None,
        };
        // 同一页用了几次时，第一次用的就是原来那个
        self.shown.contains(&page).then(|| place[0] = page.into())?;
        Some(place)
    }

    fn named_place(&self, name: &[u8]) -> Option<&Object> {
        let root = self.doc.catalog().ok()?;
        if let Some(found) = self.sub(root, b"Dests").and_then(|all| self.get(all, name)) {
            return Some(found);
        }
        let mut waiting = vec![self.sub(self.sub(root, b"Names")?, b"Dests")?];
        for _ in 0..100_000 {
            let node = waiting.pop()?;
            if let Some(names) = self.get(node, b"Names").and_then(|all| all.as_array().ok()) {
                let found =
                    names.chunks_exact(2).find(|two| self.follow(&two[0]).as_str().is_ok_and(|one| one == name));
                if let Some(two) = found {
                    return Some(self.follow(&two[1]));
                }
            }
            let kids = self.get(node, b"Kids").and_then(|all| all.as_array().ok());
            waiting.extend(kids.into_iter().flatten().filter_map(|one| self.dict_of(one)));
        }
        None
    }

    /// 从一份资源里去掉这几个名字。
    fn forget(&mut self, (id, path): &Place, names: &[Vec<u8>]) {
        let mut at = match self.doc.get_object_mut(*id) {
            Ok(Object::Dictionary(dict)) => dict,
            Ok(Object::Stream(stream)) => &mut stream.dict,
            _ => return,
        };
        for key in path {
            let Ok(Object::Dictionary(next)) = at.get_mut(key) else { return };
            at = next;
        }
        for name in names {
            at.remove(name);
        }
    }

    /// 表单里只在别的页上的域不带，里面有填的内容。
    fn trim_fields(&mut self, gone: &[ObjectId]) -> Option<ObjectId> {
        let ours: HashSet<ObjectId> = self.shown.iter().flat_map(|id| self.annots_of(*id)).collect();
        let theirs: Vec<ObjectId> =
            gone.iter().flat_map(|id| self.annots_of(*id)).filter(|one| !ours.contains(one)).collect();
        let form = self.form().cloned();
        let tops = form.as_ref().and_then(|form| self.get(form, b"Fields")).and_then(|all| all.as_array().ok());
        let mut left = HashMap::new();
        let tops: Vec<Object> = tops
            .into_iter()
            .flatten()
            .filter(|one| one.as_reference().is_ok_and(|id| self.keeps(id, &ours, &mut left, 0)))
            .cloned()
            .collect();
        for (id, kids) in left {
            if let Ok(field) = self.doc.get_dictionary_mut(id) {
                field.set("Kids", kids);
            }
        }
        for id in theirs {
            self.doc.objects.remove(&id);
        }
        // 这几页上没有表单域：默认资源里的字体是给别的页用的
        let widget = |id: &ObjectId| {
            self.get(self.page(*id), b"Subtype").is_some_and(|one| one.as_name().ok() == Some(b"Widget"))
        };
        let mut form = form.filter(|_| ours.iter().any(widget))?;
        form.set("Fields", tops);
        form.remove(b"XFA");
        form.remove(b"CO");
        Some(self.doc.add_object(form))
    }

    fn annots_of(&self, page: ObjectId) -> Vec<ObjectId> {
        let all = self.page(page).get(b"Annots").ok().and_then(|all| self.follow(all).as_array().ok());
        all.into_iter().flatten().filter_map(|one| one.as_reference().ok()).collect()
    }

    /// 这个域（或者它下面的）在不在留下的页上。`left` 记下每个上级还剩哪几个。
    fn keeps(
        &self,
        id: ObjectId,
        ours: &HashSet<ObjectId>,
        left: &mut HashMap<ObjectId, Vec<Object>>,
        deep: usize,
    ) -> bool {
        if ours.contains(&id) {
            return true;
        }
        let kids = self.get(self.page(id), b"Kids").and_then(|all| all.as_array().ok());
        let Some(kids) = kids.filter(|_| deep < 32) else { return false };
        let kept: Vec<Object> = kids
            .iter()
            .filter(|one| one.as_reference().is_ok_and(|id| self.keeps(id, ours, left, deep + 1)))
            .cloned()
            .collect();
        let any = !kept.is_empty();
        left.insert(id, kept);
        any
    }
}

/// 一个字典写在哪里：哪个对象里面，往下走哪几层。
type Place = (ObjectId, Vec<&'static [u8]>);
/// 几个字典里各有哪些名字可以去掉
type Spare = Vec<(Place, Vec<Vec<u8>>)>;

/// 资源的各类；另外的（/ProcSet、软件自己加的）不动。
const KINDS: [&[u8]; 7] = [b"XObject", b"Font", b"Pattern", b"ExtGState", b"ColorSpace", b"Shading", b"Properties"];
const FONT: usize = 1;
const COLORS: usize = 4;
/// 从图片、渐变、表单的这几项里能走到色彩空间
const TO_COLORS: [&[u8]; 7] = [b"ColorSpace", b"CS", b"Shading", b"Group", b"SMask", b"Mask", b"G"];

/// 资源里的一类，比如所有的图片。几份资源可以共用同一个。
struct Shelf<'a> {
    kind: usize,
    entries: &'a Dictionary,
    used: HashSet<&'a [u8]>,
}

/// 要的几页画了哪些资源，和 Mac 上的 pdfresources.py 同一套规则。
///
/// 很多文件让所有的页共用一份资源，每一页都登记着整份文档的图片，不去掉就会带出没选的页的内容。凡是写成 `/名字` 的都算
/// 用到，不去读懂内容：写得不规范的也不会漏。一个表单自己的资源里没有它用的名字时，阅读器会到外层、页面上去找，
/// 这样的名字在哪一份里登记着都算。
struct Drawn<'a> {
    out: &'a Out,
    shelves: Vec<Shelf<'a>>,
    at: HashMap<(Place, usize), usize>,
    /// 各份资源里的各类是 `shelves` 的第几个。第 0 份是「没有写资源」
    scopes: Vec<[Option<usize>; 7]>,
    scope_at: HashMap<Place, usize>,
    loose: [HashSet<Vec<u8>>; 7],
    seen: HashSet<ObjectId>,
    read: HashSet<(ObjectId, usize)>,
    waiting: Vec<(ObjectId, usize)>,
}

impl<'a> Drawn<'a> {
    /// 哪几份资源里的哪些名字没有用到。有内容解不开就不知道它用了什么：报错，由外面整页重画。
    fn spare(out: &'a Out, form: Option<ObjectId>) -> Result<Spare, lopdf::Error> {
        let mut drawn = Drawn {
            out,
            shelves: Vec::new(),
            at: HashMap::new(),
            scopes: vec![[None; 7]],
            scope_at: HashMap::new(),
            loose: Default::default(),
            seen: HashSet::new(),
            read: HashSet::new(),
            waiting: Vec::new(),
        };
        if let Some(form) = form {
            // 表单的默认资源：里面的字体用户填字时才用到，都留下
            let dict = out.page(form);
            drawn.default_text(dict);
            let scope = drawn.scope((form, Vec::new()), dict, b"DR");
            if let Some(shelf) = drawn.scopes[scope][FONT] {
                for (name, _) in drawn.shelves[shelf].entries {
                    drawn.take(shelf, name);
                }
            }
        }
        for id in &out.shown {
            drawn.page(*id);
        }
        drawn.follow()?;
        let mut used: HashMap<&Place, (&Dictionary, HashSet<&[u8]>)> = HashMap::new();
        for ((place, _), shelf) in &drawn.at {
            let shelf = &drawn.shelves[*shelf];
            used.entry(place).or_insert_with(|| (shelf.entries, HashSet::new())).1.extend(&shelf.used);
        }
        let spare = used.into_iter().map(|(place, (entries, used))| {
            let names = entries.iter().map(|(name, _)| name).filter(|name| !used.contains(name.as_slice()));
            (place.clone(), names.cloned().collect::<Vec<_>>())
        });
        Ok(spare.filter(|(_, names)| !names.is_empty()).collect())
    }

    fn page(&mut self, id: ObjectId) {
        let out = self.out;
        let page = out.page(id);
        let scope = self.scope((id, Vec::new()), page, b"Resources");
        if let Ok(group) = page.get(b"Group") {
            self.colors(group);
        }
        self.waiting.extend(out.doc.get_page_contents(id).into_iter().map(|stream| (stream, scope)));
        let annots = out.get(page, b"Annots").and_then(|all| all.as_array().ok());
        for item in annots.into_iter().flatten().filter_map(|one| out.dict_of(one)) {
            let mut above = Some(item);
            for _ in 0..32 {
                let Some(node) = above else { break };
                self.default_text(node);
                above = out.sub(node, b"Parent");
            }
            for holder in [&b"AP"[..], b"MK"].iter().filter_map(|key| out.sub(item, key)) {
                for (_, look) in holder {
                    match out.follow(look) {
                        Object::Dictionary(states) => states.iter().for_each(|(_, look)| self.draw(look)),
                        _ => self.draw(look),
                    }
                }
            }
        }
    }

    /// 填的字用哪个字体，写在一段文字里。
    fn default_text(&mut self, item: &'a Dictionary) {
        if let Some(text) = self.out.get(item, b"DA").and_then(|one| one.as_str().ok()) {
            names_in(text).into_iter().for_each(|name| self.anywhere(FONT, name));
        }
    }

    fn follow(&mut self) -> Result<(), lopdf::Error> {
        while let Some((id, scope)) = self.waiting.pop() {
            if !self.read.insert((id, scope)) {
                continue;
            }
            let Ok(Object::Stream(stream)) = self.out.doc.get_object(id) else { continue };
            for name in names_in(&stream.get_plain_content()?) {
                for kind in 0..KINDS.len() {
                    let mine = self.scopes[scope][kind].filter(|shelf| self.shelves[*shelf].entries.has(&name));
                    if let Some(shelf) = mine {
                        self.take(shelf, &name);
                    }
                    // 批注外观、Type 3 字体里的内嵌图，有的阅读器到页面的资源里找色彩空间，不看它们自己这份
                    if mine.is_none() || kind == COLORS {
                        self.anywhere(kind, name.clone());
                    }
                }
            }
        }
        Ok(())
    }

    /// 字典里的一项也是字典时，它写在哪里。
    fn step(&self, (id, path): &Place, dict: &'a Dictionary, key: &'static [u8]) -> Option<(Place, &'a Dictionary)> {
        let (to, value) = self.out.doc.dereference(dict.get(key).ok()?).ok()?;
        let place = match to {
            Some(to) => (to, Vec::new()),
            None => (*id, path.iter().copied().chain([key]).collect()),
        };
        Some((place, value.as_dict().ok()?))
    }

    fn scope(&mut self, owner: Place, dict: &'a Dictionary, key: &'static [u8]) -> usize {
        let Some((place, resources)) = self.step(&owner, dict, key) else { return 0 };
        if let Some(known) = self.scope_at.get(&place) {
            return *known;
        }
        let number = self.scopes.len();
        self.scopes.push([None; 7]);
        self.scope_at.insert(place.clone(), number);
        for (kind, key) in KINDS.into_iter().enumerate() {
            if let Some((place, entries)) = self.step(&place, resources, key) {
                self.scopes[number][kind] = Some(self.shelf(place, kind, entries));
            }
        }
        number
    }

    fn shelf(&mut self, place: Place, kind: usize, entries: &'a Dictionary) -> usize {
        if let Some(known) = self.at.get(&(place.clone(), kind)) {
            return *known;
        }
        let number = self.shelves.len();
        self.shelves.push(Shelf { kind, entries, used: HashSet::new() });
        self.at.insert((place, kind), number);
        for (name, _) in entries {
            // 名字里有怪字节的，各家读法不同，不好比；默认的色彩空间不用写名字就生效
            let odd = name.iter().any(|byte| matches!(byte, 0x80 | 0xff | b'#'));
            if odd || self.loose[kind].contains(name) || (kind == COLORS && name.starts_with(b"Default")) {
                self.take(number, name);
            }
        }
        number
    }

    fn anywhere(&mut self, kind: usize, name: Vec<u8>) {
        if self.loose[kind].contains(&name) {
            return;
        }
        for shelf in 0..self.shelves.len() {
            if self.shelves[shelf].kind == kind {
                self.take(shelf, &name);
            }
        }
        self.loose[kind].insert(name);
    }

    fn take(&mut self, shelf: usize, name: &[u8]) {
        let Shelf { kind, entries, used } = &mut self.shelves[shelf];
        let (kind, entries) = (*kind, *entries);
        if used.contains(name) || !entries.has(name) {
            return;
        }
        if let Some((name, value)) = entries.iter().find(|(known, _)| known.as_slice() == name) {
            used.insert(name);
            self.open(kind, value);
        }
    }

    fn open(&mut self, kind: usize, value: &'a Object) {
        let out = self.out;
        let Some(dict) = out.dict_of(value) else { return self.colors(value) };
        match KINDS[kind] {
            b"Font" => self.font(value),
            b"Properties" => {}
            b"XObject" => {
                self.colors(value);
                if out.get(dict, b"Subtype").and_then(|one| one.as_name().ok()) != Some(b"Image") {
                    self.draw(value);
                }
            }
            b"Pattern" => {
                self.colors(value);
                self.draw(value);
                if let Some(state) = out.sub(dict, b"ExtGState") {
                    self.state(state);
                }
            }
            b"ExtGState" => self.state(dict),
            _ => self.colors(value),
        }
    }

    /// 图形状态里的软蒙版（一个表单）和字体。
    fn state(&mut self, state: &'a Dictionary) {
        if let Some(form) = self.out.sub(state, b"SMask").and_then(|mask| mask.get(b"G").ok()) {
            self.draw(form);
        }
        if let Some(font) = self.out.get(state, b"Font").and_then(|one| one.as_array().ok()?.first()) {
            self.font(font);
        }
    }

    /// Type 3 字体的每个字都是一段内容。
    fn font(&mut self, value: &'a Object) {
        let Some(font) = self.out.dict_of(value) else { return };
        let Some(glyphs) = self.out.sub(font, b"CharProcs") else { return };
        let scope = match self.out.doc.dereference(value) {
            Ok((Some(id), _)) => self.scope((id, Vec::new()), font, b"Resources"),
            _ => 0, // 直接写在资源里的，它用的名字在哪一份里都算
        };
        self.waiting.extend(glyphs.iter().filter_map(|(_, glyph)| Some((glyph.as_reference().ok()?, scope))));
    }

    /// 画了一个表单、图案或者批注外观。
    fn draw(&mut self, value: &'a Object) {
        let Ok((Some(id), Object::Stream(form))) = self.out.doc.dereference(value) else { return };
        if self.seen.insert(id) {
            self.colors(value);
            let scope = self.scope((id, Vec::new()), &form.dict, b"Resources");
            self.waiting.push((id, scope));
        }
    }

    /// 图片、渐变的色彩空间可以写成资源里的名字，一个色彩空间也可以建在另一个上面。
    fn colors(&mut self, value: &'a Object) {
        let (mut waiting, mut seen) = (vec![value], HashSet::new());
        while let Some(value) = waiting.pop() {
            let value = self.out.follow(value);
            if !seen.insert(std::ptr::from_ref(value)) {
                continue;
            }
            match value {
                Object::Name(name) => self.anywhere(COLORS, name.clone()),
                Object::Array(all) => waiting.extend(all),
                _ => {
                    let dict = self.out.dict_of(value);
                    waiting.extend(
                        dict.into_iter().flat_map(|dict| TO_COLORS.iter().filter_map(|key| dict.get(key).ok())),
                    );
                }
            }
        }
    }
}

struct Annot {
    /// 在 /Annots 里第几个
    at: usize,
    widget: bool,
    /// 屏幕上不画的没有：写了字也不能冒出来，只是把它隐藏
    look: Option<ObjectId>,
    place: Matrix,
    /// 占的地方，页面上看到的坐标
    shown: Rect,
}

// ------------------------------------------------------------ 小工具

/// 登记进资源里，返回起的名字。导出过的文件再导入、再导出，这样的名字已经有了。
fn named(objects: &mut Dictionary, stem: &str, id: ObjectId) -> String {
    let name = (0..).map(|n| if n == 0 { stem.to_owned() } else { format!("{stem}{n}") });
    let name = name.into_iter().find(|name| !objects.has(name.as_bytes())).unwrap_or_default();
    objects.set(name.as_bytes(), id);
    name
}

/// 内容画完时还有几层 `q` 没还原。写得不规范（多还原了、字没写完、读不懂）是 None。
fn left_open(content: &[u8]) -> Option<usize> {
    let all = Content::decode(content).ok()?;
    let (mut depth, mut text) = (0usize, false);
    for one in &all.operations {
        match one.operator.as_str() {
            "q" => depth += 1,
            "Q" => depth = depth.checked_sub(1)?,
            "BT" => text = true,
            "ET" => text = false,
            // 没有读完就停下的：后面还有字，却没有操作了
            _ => {}
        }
    }
    let empty = all.operations.is_empty() && content.iter().any(|byte| !byte.is_ascii_whitespace());
    (!text && !empty).then_some(depth)
}

/// 内容里写成 `/名字` 的，照原样的和 `#41` 换成字的都算。
fn names_in(content: &[u8]) -> HashSet<Vec<u8>> {
    let ends = |byte: &u8| b"\0\t\n\x0c\r ()<>[]{}/%".contains(byte);
    let hex = |byte: Option<&u8>| char::from(*byte?).to_digit(16);
    let mut names = HashSet::new();
    let mut rest = content;
    while let Some(at) = rest.iter().position(|byte| *byte == b'/') {
        rest = &rest[at + 1..];
        let raw = &rest[..rest.iter().position(ends).unwrap_or(rest.len())];
        if raw.contains(&b'#') {
            let (mut plain, mut at) = (Vec::with_capacity(raw.len()), 0);
            while at < raw.len() {
                match (raw[at], hex(raw.get(at + 1)), hex(raw.get(at + 2))) {
                    (b'#', Some(high), Some(low)) => {
                        plain.push((high * 16 + low) as u8);
                        at += 3;
                    }
                    (byte, ..) => {
                        plain.push(byte);
                        at += 1;
                    }
                }
            }
            names.insert(plain);
        }
        if !names.contains(raw) {
            names.insert(raw.to_vec());
        }
    }
    names
}

/// 先经过 `a`，再经过 `b`。
fn times(a: Matrix, b: Matrix) -> Matrix {
    [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    ]
}

fn inverse([a, b, c, d, e, f]: Matrix) -> Matrix {
    let det = a * d - b * c;
    [d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det]
}

/// 一个框经过 `m` 以后占的地方。
fn bounds(r: Rect, m: Matrix) -> Rect {
    let corners = [(r[0], r[1]), (r[2], r[1]), (r[0], r[3]), (r[2], r[3])]
        .map(|(x, y)| (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]));
    let least = |pick: fn(&(f64, f64)) -> f64| corners.iter().map(pick).fold(f64::INFINITY, f64::min);
    let most = |pick: fn(&(f64, f64)) -> f64| corners.iter().map(pick).fold(f64::NEG_INFINITY, f64::max);
    [least(|p| p.0), least(|p| p.1), most(|p| p.0), most(|p| p.1)]
}

fn numbers(m: &Matrix) -> String {
    m.map(|one| format!("{one:.6}").trim_end_matches('0').trim_end_matches('.').to_owned()).join(" ")
}

/// 一笔 `[半径, x, y, …]` 有没有画到框里。
fn crosses(line: &[f64], r: Rect) -> bool {
    let Some((radius, points)) = line.split_first() else { return false };
    let r = [r[0] - radius, r[1] - radius, r[2] + radius, r[3] + radius];
    let points: Vec<&[f64]> = points.chunks_exact(2).collect();
    let within = |a: &[f64], b: &[f64]| {
        // 线段剪到框里还剩不剩（Liang–Barsky）
        let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
        let (mut from, mut to) = (0.0f64, 1.0f64);
        for (p, q) in [(-dx, a[0] - r[0]), (dx, r[2] - a[0]), (-dy, a[1] - r[1]), (dy, r[3] - a[1])] {
            if p == 0.0 {
                if q < 0.0 {
                    return false;
                }
            } else if p < 0.0 {
                from = from.max(q / p);
            } else {
                to = to.min(q / p);
            }
        }
        from <= to
    };
    points.first().is_some_and(|one| within(one, one)) || points.windows(2).any(|two| within(two[0], two[1]))
}

/// 两个框叠着，不只是压着一条边。
fn stacked(a: Rect, b: Rect) -> bool {
    (0..2).all(|i| {
        let deep = a[i + 2].min(b[i + 2]) - a[i].max(b[i]);
        deep > HAIRLINE.min((a[i + 2] - a[i]) / 2.0).min((b[i + 2] - b[i]) / 2.0)
    })
}
