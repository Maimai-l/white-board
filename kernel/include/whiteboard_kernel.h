// 白板同步内核的 C 接口（原型）。说明在 src/ffi.rs，每个函数上面都有。
//
// 文字和 JSON 是以零结尾的 UTF-8；字节用指针加长度。每个 wbk_result 用完都要交给 wbk_free。
#ifndef WHITEBOARD_KERNEL_H
#define WHITEBOARD_KERNEL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct wbk_kernel wbk_kernel;

enum { WBK_OK = 0, WBK_NONE = 1, WBK_FAILED = 2 };

typedef struct {
    int32_t status;  // WBK_OK：data 是结果；WBK_NONE：没有；WBK_FAILED：data 是原因
    uint8_t *data;
    size_t len;
} wbk_result;

void wbk_free(wbk_result result);

wbk_kernel *wbk_open(const char *root, wbk_result *problem);
void wbk_close(wbk_kernel *kernel);  // 不存盘

wbk_result wbk_open_board(const wbk_kernel *kernel, const char *id, const char *create_json);
wbk_result wbk_snapshot(const wbk_kernel *kernel, const char *id);
wbk_result wbk_apply(const wbk_kernel *kernel, const char *id, const char *cid, const char *op_json,
                     const char *before_json);
wbk_result wbk_ops_since(const wbk_kernel *kernel, const char *id, const char *epoch, uint64_t seq);
wbk_result wbk_boards(const wbk_kernel *kernel);
wbk_result wbk_edit_meta(const wbk_kernel *kernel, const char *id, const char *patch_json, bool quiet);
wbk_result wbk_replace(const wbk_kernel *kernel, const char *id, const char *meta_json, const char *strokes_json);
wbk_result wbk_edit_pages(const wbk_kernel *kernel, const char *id, const char *action, size_t index);
wbk_result wbk_delete(const wbk_kernel *kernel, const char *id);
wbk_result wbk_flush(const wbk_kernel *kernel);
wbk_result wbk_events(const wbk_kernel *kernel);

wbk_result wbk_have(const wbk_kernel *kernel);
wbk_result wbk_changes(const wbk_kernel *kernel, const uint8_t *have, size_t len);
wbk_result wbk_merge(const wbk_kernel *kernel, const uint8_t *changes, size_t len);

wbk_result wbk_import(const wbk_kernel *kernel, const char *id, const uint8_t *file, size_t len);
wbk_result wbk_export(const wbk_kernel *kernel, const char *id);

// iPad 自己的白板库：网页的每条消息、每个请求由它回答（src/host.rs）
typedef struct wbk_host wbk_host;

wbk_host *wbk_host_open(const char *root, const char *about_json, wbk_result *problem);
void wbk_host_close(wbk_host *host);  // 不存盘
uint64_t wbk_host_connect(const wbk_host *host);
wbk_result wbk_host_gone(const wbk_host *host, uint64_t conn);
wbk_result wbk_host_receive(const wbk_host *host, uint64_t conn, const char *words);
wbk_result wbk_host_next(const wbk_host *host, uint64_t *conn);  // WBK_NONE：没有了；空的：断开这条连接
wbk_result wbk_host_flush(const wbk_host *host);                 // WBK_NONE：没有都存下
wbk_result wbk_host_request(const wbk_host *host, const char *method, const char *path, const uint8_t *body,
                            size_t len, uint16_t *status);  // 结果是「类型、换行、内容」

// 导出 PDF：原件的几页加上画好的笔迹（src/pdf.rs）。pages 是
// [{"source": 原件的第几页, "drawn": 画好的那一份的第几页, "ink": [[半径, x, y, …]…]}…]
wbk_result wbk_pdf_export(const uint8_t *original, size_t original_len, const uint8_t *drawn, size_t drawn_len,
                          const char *pages_json);

// 和配对的 Mac 同步（src/peer.rs）
typedef struct wbk_peer wbk_peer;
typedef struct wbk_body wbk_body;

// 替内核发一个请求，等到回答才返回：回答的内容用 wbk_answer 交，返回状态码，连不上返回 0
typedef uint16_t (*wbk_ask)(void *context, const char *method, const char *path, const uint8_t *body, size_t len,
                            wbk_body *answer);
void wbk_answer(wbk_body *answer, const uint8_t *data, size_t len);

wbk_peer *wbk_peer_open(const char *root, wbk_result *problem);
void wbk_peer_close(wbk_peer *peer);
// 这一轮看过几块白板，*total 是一共几块。别的线程正在同步时也能问
size_t wbk_peer_progress(const wbk_peer *peer, size_t *total);
// 同步一轮，要等好几个请求，放在后台线程里。files 是 0 时同步白板，否则去要缺的原件和图片，最多这么多个
wbk_result wbk_host_sync(const wbk_host *host, const wbk_peer *peer, size_t files, wbk_ask ask, void *context);

#ifdef __cplusplus
}
#endif
#endif
