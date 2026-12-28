//! 给 Python 和 Swift 用的 C 接口（include/whiteboard_kernel.h）。只有这个文件和裸指针打交道。
//!
//! 文字和 JSON 用以零结尾的 UTF-8，别的用指针加长度。结果是一段字节加一个状态，用完交给 `wbk_free`。
//! 同一个内核可以在几个线程里同时用。事件不回调，由调用方取走（`wbk_events`）：不用管回调在哪个线程上。

use std::ffi::{c_char, c_void, CStr, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::Path;
use std::sync::Arc;

use serde_json::value::RawValue;
use serde_json::{json, Value};

use crate::board::Receipt;
use crate::host::Host;
use crate::kernel::{Event, Kernel};
use crate::pdf;
use crate::peer::{Answer, Peer, Request};
use crate::things::parse_json;

/// 做到了，`data` 是结果
const OK: i32 = 0;
/// 没有这样东西（白板不存在、补不齐、不合法），没有结果
const NONE: i32 = 1;
/// 出错了，`data` 是原因
const FAILED: i32 = 2;

#[repr(C)]
pub struct WbkResult {
    status: i32,
    data: *mut u8,
    len: usize,
}

impl WbkResult {
    fn new(status: i32, data: Vec<u8>) -> WbkResult {
        let mut data = data.into_boxed_slice();
        let out = WbkResult { status, data: data.as_mut_ptr(), len: data.len() };
        std::mem::forget(data);
        out
    }
}

type Done = Result<Option<Vec<u8>>, String>;

/// 出错也好、代码里有错也好，都不能越过语言的边界往外抛。
fn guard(work: impl FnOnce() -> Done) -> WbkResult {
    match catch_unwind(AssertUnwindSafe(work)) {
        Ok(Ok(Some(data))) => WbkResult::new(OK, data),
        Ok(Ok(None)) => WbkResult::new(NONE, Vec::new()),
        Ok(Err(reason)) => WbkResult::new(FAILED, reason.into_bytes()),
        Err(panic) => {
            let text = panic.downcast_ref::<String>().map(String::as_str);
            let why = text.or(panic.downcast_ref::<&str>().copied()).unwrap_or("没有说明");
            WbkResult::new(FAILED, format!("内核里出错了：{why}").into_bytes())
        }
    }
}

/// # Safety
/// `at` 是空指针，或者指向以零结尾、调用期间不变的字节。
unsafe fn text<'a>(at: *const c_char) -> Result<&'a str, String> {
    if at.is_null() {
        return Ok("");
    }
    CStr::from_ptr(at).to_str().map_err(|exc| format!("不是 UTF-8：{exc}"))
}

/// # Safety
/// `at` 指向 `len` 个字节，调用期间不变。
unsafe fn slice<'a>(at: *const u8, len: usize) -> &'a [u8] {
    if at.is_null() || len == 0 {
        return &[];
    }
    std::slice::from_raw_parts(at, len)
}

fn parse(text: &str) -> Result<Value, String> {
    parse_json(text).map_err(|exc| format!("不是合法的 JSON：{exc}"))
}

/// 操作本来就是一段 JSON，原样放进去，不解开再写一遍。
fn raw(op: &Arc<str>) -> Result<&RawValue, String> {
    serde_json::from_str(op).map_err(|exc| exc.to_string())
}

fn write(value: &impl serde::Serialize) -> Done {
    serde_json::to_vec(value).map(Some).map_err(|exc| exc.to_string())
}

fn receipt(receipt: &Receipt) -> Done {
    #[derive(serde::Serialize)]
    struct Out<'a> {
        status: &'a str,
        seq: u64,
        op: Option<&'a RawValue>,
        reason: Option<&'a str>,
    }
    write(&match receipt {
        Receipt::Applied { seq, op } => Out { status: "applied", seq: *seq, op: Some(raw(op)?), reason: None },
        Receipt::Unchanged { seq } => Out { status: "unchanged", seq: *seq, op: None, reason: None },
        Receipt::Rejected { seq, reason } => Out { status: "rejected", seq: *seq, op: None, reason: Some(reason) },
    })
}

/// 打开 `root` 这个白板库。打不开时返回空指针，`problem` 里是原因。
///
/// # Safety
/// `root` 是以零结尾的字节；`problem` 可以写。
#[no_mangle]
pub unsafe extern "C" fn wbk_open(root: *const c_char, problem: *mut WbkResult) -> *mut Kernel {
    let mut made = None;
    let done = guard(|| {
        made = Some(Kernel::open(Path::new(text(root)?))?);
        Ok(None)
    });
    problem.write(done);
    made.map_or(std::ptr::null_mut(), |kernel| Box::into_raw(Box::new(kernel)))
}

/// 关掉。不存盘：要存先调 `wbk_flush`。
///
/// # Safety
/// `kernel` 来自 `wbk_open`，之后不再用，也没有别的线程还在用。
#[no_mangle]
pub unsafe extern "C" fn wbk_close(kernel: *mut Kernel) {
    if !kernel.is_null() {
        drop(Box::from_raw(kernel));
    }
}

/// # Safety
/// `result` 是这里给出去的，只交回来一次。
#[no_mangle]
pub unsafe extern "C" fn wbk_free(result: WbkResult) {
    if !result.data.is_null() {
        drop(Box::from_raw(std::ptr::slice_from_raw_parts_mut(result.data, result.len)));
    }
}

/// `create` 是 JSON，空的表示不新建。
///
/// # Safety
/// 下面每一个都一样：`kernel` 来自 `wbk_open` 还没关，文字以零结尾，字节的长度是对的。
#[no_mangle]
pub unsafe extern "C" fn wbk_open_board(kernel: &Kernel, id: *const c_char, create: *const c_char) -> WbkResult {
    guard(|| {
        let create = text(create)?;
        let create = if create.is_empty() { None } else { Some(parse(create)?) };
        Ok(kernel.open_board(text(id)?, create.as_ref())?.map(String::into_bytes))
    })
}

/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_snapshot(kernel: &Kernel, id: *const c_char) -> WbkResult {
    guard(|| Ok(kernel.snapshot(text(id)?).map(String::into_bytes)))
}

/// 结果是回执：`{"status", "seq", "op", "reason"}`。`before` 可以是空的。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_apply(
    kernel: &Kernel,
    id: *const c_char,
    cid: *const c_char,
    op: *const c_char,
    before: *const c_char,
) -> WbkResult {
    guard(|| receipt(&kernel.apply(text(id)?, text(cid)?, text(op)?, text(before)?)))
}

/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_ops_since(
    kernel: &Kernel,
    id: *const c_char,
    epoch: *const c_char,
    seq: u64,
) -> WbkResult {
    guard(|| match kernel.ops_since(text(id)?, text(epoch)?, seq) {
        Some(ops) => write(&ops.iter().map(raw).collect::<Result<Vec<_>, _>>()?),
        None => Ok(None),
    })
}

/// 白板列表：`{编号: 元数据}`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_boards(kernel: &Kernel) -> WbkResult {
    guard(|| write(&kernel.boards()))
}

/// 结果是改过的元数据；不合法、没有这块时没有结果。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_edit_meta(
    kernel: &Kernel,
    id: *const c_char,
    patch: *const c_char,
    quiet: bool,
) -> WbkResult {
    guard(|| kernel.edit_meta(text(id)?, &parse(text(patch)?)?, quiet).map_or(Ok(None), |meta| write(&meta)))
}

/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_replace(
    kernel: &Kernel,
    id: *const c_char,
    meta: *const c_char,
    strokes: *const c_char,
) -> WbkResult {
    guard(|| {
        // 内容里有坏数（NaN）时 JSON 就读不出来：和别的不合法一样，没有结果
        let (Ok(meta), Ok(Value::Array(strokes))) = (parse(text(meta)?), parse(text(strokes)?)) else {
            return Ok(None);
        };
        kernel.replace(text(id)?, &meta, &strokes).map_or(Ok(None), |meta| write(&meta))
    })
}

/// 文档板插入、删除一页空白：`insert-before`、`insert-after`、`delete` 第几页（从 0 起）。结果是新的元数据，做不了时没有
/// 结果。之后要重取整块。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_edit_pages(
    kernel: &Kernel,
    id: *const c_char,
    action: *const c_char,
    index: usize,
) -> WbkResult {
    guard(|| kernel.edit_pages(text(id)?, text(action)?, index).map_or(Ok(None), |meta| write(&meta)))
}

/// 删整块。没有这块时没有结果。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_delete(kernel: &Kernel, id: *const c_char) -> WbkResult {
    guard(|| Ok(kernel.delete(text(id)?).then(Vec::new)))
}

/// 存盘，会等到写完；可以在别的线程里调。结果是没存上的：`{编号: 原因}`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_flush(kernel: &Kernel) -> WbkResult {
    guard(|| write(&kernel.flush()))
}

/// 取走发生过的事，按先后：`[["changed", 编号, 操作], ["saved", 编号, seq], ["failed", 编号, 原因], ["reset", 编号, null]]`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_events(kernel: &Kernel) -> WbkResult {
    guard(|| {
        let events = kernel.take_events();
        let mut out = Vec::with_capacity(events.len());
        for event in &events {
            let (name, id, what) = match event {
                Event::Changed(id, op) => ("changed", id, raw(op)?.to_owned()),
                Event::Saved(id, seq) => {
                    ("saved", id, serde_json::value::to_raw_value(seq).map_err(|e| e.to_string())?)
                }
                Event::Failed(id, why) => {
                    ("failed", id, serde_json::value::to_raw_value(why).map_err(|e| e.to_string())?)
                }
                Event::Reset(id) => ("reset", id, raw(&"null".into())?.to_owned()),
            };
            out.push((name, id, what));
        }
        write(&out)
    })
}

/// 这台有了哪些改动，发给对方。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_have(kernel: &Kernel) -> WbkResult {
    guard(|| Ok(Some(kernel.have())))
}

/// 对方缺的，`have` 是对方的 `wbk_have`。什么都不缺时没有结果。整段交给对方的 `wbk_merge`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_changes(kernel: &Kernel, have: *const u8, len: usize) -> WbkResult {
    guard(|| {
        let parts = kernel.changes_for(slice(have, len))?;
        let mut out = Vec::new();
        for part in &parts {
            crate::points::put(&mut out, part.len() as u64);
            out.extend_from_slice(part);
        }
        Ok((!parts.is_empty()).then_some(out))
    })
}

/// 合进对方送来的。结果是合不进去的和原因（JSON 数组），别的照样合。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_merge(kernel: &Kernel, changes: *const u8, len: usize) -> WbkResult {
    guard(|| {
        let mut rest = slice(changes, len);
        let mut refused = Vec::new();
        while !rest.is_empty() {
            let part = crate::points::get(&mut rest).and_then(|len| rest.split_at_checked(len as usize));
            let (part, after) = part.ok_or("收到的不完整")?;
            rest = after;
            refused.extend(kernel.merge(part).err());
        }
        write(&json!(refused))
    })
}

/// 导入一个 `.wbz`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_import(kernel: &Kernel, id: *const c_char, file: *const u8, len: usize) -> WbkResult {
    guard(|| kernel.import_wbz(text(id)?, slice(file, len)).map(|()| Some(Vec::new())))
}

/// 导出成 `.wbz`。
///
/// # Safety
/// 同 `wbk_open_board`。
#[no_mangle]
pub unsafe extern "C" fn wbk_export(kernel: &Kernel, id: *const c_char) -> WbkResult {
    guard(|| Ok(kernel.export_wbz(text(id)?)))
}

// ------------------------------------------------------------ 和配对的 Mac 同步（peer.rs）

/// 外壳替内核发一个请求，等到回答才返回。`method`、`path` 以零结尾，`body` 有 `len` 字节，只在调用期间有效。
/// 回答的内容交给 `wbk_answer`，状态码是返回值；连不上返回 0。
pub type WbkAsk = unsafe extern "C" fn(
    context: *mut c_void,
    method: *const c_char,
    path: *const c_char,
    body: *const u8,
    len: usize,
    answer: *mut Vec<u8>,
) -> u16;

/// 在 `WbkAsk` 里交回答的内容。可以分几次交，接在后面。
///
/// # Safety
/// `answer` 是这次 `WbkAsk` 收到的那个，`data` 有 `len` 字节。
#[no_mangle]
pub unsafe extern "C" fn wbk_answer(answer: *mut Vec<u8>, data: *const u8, len: usize) {
    if len > 0 {
        (*answer).extend_from_slice(std::slice::from_raw_parts(data, len));
    }
}

/// 和一台 Mac 的一个白板库同步用的记录，存在 `root` 里。失败时返回空指针。
///
/// # Safety
/// 同 `wbk_open`。
#[no_mangle]
pub unsafe extern "C" fn wbk_peer_open(root: *const c_char, problem: *mut WbkResult) -> *mut Peer {
    let mut peer = std::ptr::null_mut();
    let result = guard(|| {
        peer = Box::into_raw(Box::new(Peer::open(Path::new(text(root)?), crate::kernel::clock())?));
        Ok(None)
    });
    if problem.is_null() {
        wbk_free(result);
    } else {
        problem.write(result);
    }
    peer
}

/// # Safety
/// `peer` 来自 `wbk_peer_open`，只能关一次，没有正在同步。
#[no_mangle]
pub unsafe extern "C" fn wbk_peer_close(peer: *mut Peer) {
    if !peer.is_null() {
        drop(Box::from_raw(peer));
    }
}

/// 这一轮看过几块白板、一共几块。
///
/// # Safety
/// `peer` 还没关，`total` 能写。别的线程正在同步时也能调。
#[no_mangle]
pub unsafe extern "C" fn wbk_peer_progress(peer: &Peer, total: &mut usize) -> usize {
    let (seen, all) = peer.progress();
    *total = all;
    seen
}

/// 同步一轮，要等好几个请求，放在后台线程里调。`files` 是 0 时同步白板；否则去要缺的原件和图片，最多这么多个，
/// 可以和前一种同时调。结果是 `{"done", "files", "left", "failed": {编号: 原因}, "held": [没同步成、它还缺这边写的]}`；连不上时出错，`data` 是原因。之后用 `wbk_host_next` 取要告诉网页的。
///
/// # Safety
/// `host`、`peer` 还没关；`ask` 能在这个线程上调，`context` 原样给它。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_sync(
    host: &Host,
    peer: &Peer,
    files: usize,
    ask: WbkAsk,
    context: *mut c_void,
) -> WbkResult {
    guard(|| {
        let call = |request: Request| {
            let (Ok(method), Ok(path)) = (CString::new(request.method), CString::new(request.path)) else {
                return Answer { status: 400, body: Vec::new() };
            };
            let mut body = Vec::new();
            let (data, len) = (request.body.as_ptr(), request.body.len());
            let status = ask(context, method.as_ptr(), path.as_ptr(), data, len, &mut body);
            Answer { status, body }
        };
        let round = host.sync(peer, files, &call)?;
        write(&json!({
            "done": round.done, "files": round.files, "left": round.left, "failed": round.failed, "held": round.held,
        }))
    })
}

// ------------------------------------------------------------ iPad 自己的白板库（host.rs）

/// 打开（没有就新建）一个白板库，网页的每条消息由它回答。`about` 是握手时告诉网页的 JSON。失败时返回空指针。
///
/// # Safety
/// 同 `wbk_open`。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_open(
    root: *const c_char,
    about: *const c_char,
    problem: *mut WbkResult,
) -> *mut Host {
    let mut host = std::ptr::null_mut();
    let result = guard(|| {
        host = Box::into_raw(Box::new(Host::open(Path::new(text(root)?), parse(text(about)?)?)?));
        Ok(None)
    });
    if problem.is_null() {
        wbk_free(result);
    } else {
        problem.write(result);
    }
    host
}

/// 不存盘就关；要存先调 `wbk_host_flush`。
///
/// # Safety
/// `host` 来自 `wbk_host_open`，只能关一次。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_close(host: *mut Host) {
    if !host.is_null() {
        drop(Box::from_raw(host));
    }
}

/// 网页要一条连接，返回它的号。
///
/// # Safety
/// 下面每一个都一样：`host` 来自 `wbk_host_open` 还没关，文字以零结尾，字节的长度是对的。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_connect(host: &Host) -> u64 {
    host.connect()
}

/// 连接断了。
///
/// # Safety
/// 同 `wbk_host_connect`。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_gone(host: &Host, conn: u64) -> WbkResult {
    guard(|| {
        host.gone(conn);
        Ok(None)
    })
}

/// 网页在这条连接上发来一条。之后用 `wbk_host_next` 取要发出去的。
///
/// # Safety
/// 同 `wbk_host_connect`。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_receive(host: &Host, conn: u64, words: *const c_char) -> WbkResult {
    guard(|| {
        host.receive(conn, text(words)?);
        Ok(None)
    })
}

/// 下一条要发出去的，`conn` 里写上给哪条连接；空的是断开它。没有了返回 `WBK_NONE`。
///
/// # Safety
/// 同 `wbk_host_connect`，`conn` 能写。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_next(host: &Host, conn: *mut u64) -> WbkResult {
    guard(|| {
        Ok(host.next().map(|(to, words)| {
            conn.write(to);
            words.unwrap_or_default().into_bytes()
        }))
    })
}

/// 存下所有改动。都存下了返回 `WBK_OK`，没有都存下返回 `WBK_NONE`。可以在别的线程里调。
///
/// # Safety
/// 同 `wbk_host_connect`。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_flush(host: &Host) -> WbkResult {
    guard(|| Ok(host.flush().then(Vec::new)))
}

/// 导出 PDF：`original` 的几页加上 `drawn` 里画好的笔迹（src/pdf.rs）。`pages` 是 JSON
/// `[{"source": 原件的第几页, "drawn": 画好的那一份的第几页, "ink": [[半径, x, y, …]…]}…]`，前两样没有就是 null。
///
/// # Safety
/// 文字以零结尾，字节的长度是对的。
#[no_mangle]
pub unsafe extern "C" fn wbk_pdf_export(
    original: *const u8,
    original_len: usize,
    drawn: *const u8,
    drawn_len: usize,
    pages: *const c_char,
) -> WbkResult {
    guard(|| {
        let pages: Vec<pdf::Page> = serde_json::from_str(text(pages)?).map_err(|exc| format!("pages 不对：{exc}"))?;
        pdf::export(slice(original, original_len), slice(drawn, drawn_len), &pages).map(Some)
    })
}

/// 网页的一个 HTTP 请求。`status` 里写上状态码，结果是「类型、换行、内容」。
///
/// # Safety
/// 同 `wbk_host_connect`，`status` 能写。
#[no_mangle]
pub unsafe extern "C" fn wbk_host_request(
    host: &Host,
    method: *const c_char,
    path: *const c_char,
    body: *const u8,
    len: usize,
    status: *mut u16,
) -> WbkResult {
    guard(|| {
        let reply = host.request(text(method)?, text(path)?, slice(body, len));
        status.write(reply.status);
        Ok(Some([reply.kind.as_bytes(), b"\n", &reply.body].concat()))
    })
}
