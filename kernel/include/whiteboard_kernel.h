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

#ifdef __cplusplus
}
#endif
#endif
