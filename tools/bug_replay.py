"""把用户报过的 bug 重新放回代码里，看测试还抓不抓得住。

每一条是一个真实出过的问题（用户原话在 ``bug`` 里）：在产品代码里把当初的修复撤掉或改坏
（``file`` 里的 ``old`` 换成 ``new``），跑当初为它写的测试（``tests``），测试必须失败。
测试照样通过的就是「放过去了」：那个测试已经保护不了这个修复，要改测试。

用法::

    python tools/bug_replay.py            # 全部跑一遍
    python tools/bug_replay.py text-line  # 只跑 id 里含这段字的

每条改完马上还原（出错也还原）。运行前工作区里这些文件不能有没提交的改动。
新修一个用户报的 bug 时，在 REPLAYS 里加一条。
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Replay:
    id: str
    bug: str  # 用户怎么说的 / 哪一条 backlog
    file: str
    old: str
    new: str
    tests: Sequence[str]


REPLAYS: List[Replay] = [
    Replay(
        "icon-misaligned",
        "Mac 工具栏的图标没对齐（025，荧光笔往下偏）",
        "whiteboard/web/static/js/icons.js",
        "highlighter: shift(0, 0.63,",
        "highlighter: shift(0, 3.4,",
        ["tests/e2e/test_chrome.py::test_toolbar_icons_sit_in_the_middle_of_their_buttons"],
    ),
    Replay(
        "tool-letters",
        "P M H E L T 切工具（025）",
        "whiteboard/web/static/js/app.js",
        'const tool = Object.keys(TOOL_KEYS).find((name) => TOOL_KEYS[name] === key) || (key === "V" ? "lasso" : null);',
        "const tool = null;",
        ["tests/e2e/test_chrome.py::test_single_letter_keys_pick_tools"],
    ),
    Replay(
        "mac-font-weight",
        "界面字比访达的粗（025）",
        "whiteboard/web/static/css/app.css",
        "  font-family: system-ui, -apple-system, BlinkMacSystemFont, sans-serif;\n  font-size: 13px;\n  font-weight: 400;",
        '  font-family: -apple-system, "PingFang SC", sans-serif;\n  font-size: 14px;\n  font-weight: 500;',
        ["tests/e2e/test_chrome.py::test_mac_interface_text_is_the_regular_system_font"],
    ),
    Replay(
        "text-line-extra",
        "文字框边框额外卡了一行，无法伸缩（12-13）",
        "whiteboard/web/static/js/text-tool.js",
        'const placeholder = last && last.nodeType === 1 && last.tagName === "BR" ? last : null;',
        "const placeholder = null;",
        [
            "tests/e2e/test_text.py::test_a_line_break_at_the_end_adds_one_line_not_two",
            "tests/e2e/test_text.py::test_the_bottom_edge_cannot_go_above_the_last_line",
        ],
    ),
    Replay(
        "text-trash",
        "没有删除文本框的选项（026）",
        "whiteboard/web/static/js/text-format.js",
        'node.style.display = this.state.removable ? "" : "none";',
        'node.style.display = "none";',
        ["tests/e2e/test_text.py::test_the_trash_in_the_format_bar_deletes_a_selected_box"],
    ),
    Replay(
        "blank-page-delete",
        "幽灵空白页，报无法删除（020）",
        "whiteboard/models.py",
        'return {"mode": "fixed", "width": round(width, 2), "height": round(height, 2)}',
        'return {"mode": "fixed", "width": width, "height": height}',
        [
            "tests/test_models.py::test_doc_canvas_survives_sanitizing_for_every_page_count",
            "tests/e2e/test_doc_pages.py::test_a_blank_page_between_real_a4_pages_can_be_deleted",
        ],
    ),
    Replay(
        "ruler-portrait",
        "竖屏时尺子拖不到底（026）",
        "whiteboard/web/static/js/ruler-view.js",
        "if (this.observer) this.observer.observe(stage);",
        "",
        ["tests/e2e/test_ruler.py::test_after_turning_the_ipad_the_ruler_reaches_the_bottom"],
    ),
    Replay(
        "popover-tap-close",
        "笔粗细面板点空白处关不掉（026）",
        "whiteboard/web/static/js/pkpicker.js",
        '          this._closePop();\n          if (event.pointerType === "pen") return;',
        '          if (event.pointerType === "pen") return;',
        ["tests/e2e/test_picker.py::test_a_tap_on_the_board_closes_the_size_popover_without_drawing"],
    ),
    Replay(
        "jump-from-library",
        "设置里的「前往」点了没反应（026）",
        "whiteboard/web/static/js/app.js",
        "    if (this.ui.gallery) this.ui.closeGallery();\n    this.justArrived = false;",
        "    this.justArrived = false;",
        ["tests/e2e/test_device_jump.py::test_go_from_the_library_settings_closes_the_library_and_jumps"],
    ),
    Replay(
        "legacy-shell-update",
        "旧外壳为什么没有自动提示更新（12-13）",
        "whiteboard/ipadshell.py",
        "elif _build_key(build) <= _build_key(LEGACY_LAST_BUILD):",
        "elif False:",
        ["tests/test_ipadshell.py"],
    ),
    Replay(
        "export-shape",
        "导出和输入对不上，尤其是 PDF 和 PNG（019）",
        "whiteboard/inkpdf.py",
        "    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat) - 2, 3)]",
        "    return [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat) - 2, 3)][::3]",
        [
            "tests/e2e/test_export_matches_screen.py::test_the_png_export_draws_the_ink_where_the_screen_does",
            "tests/e2e/test_export_matches_screen.py::test_the_pdf_export_draws_the_ink_where_the_screen_does",
        ],
    ),
    Replay(
        "icon-svg-shift",
        "Mac 工具栏的图标没对齐：整个图标在按钮里挪了位（独立审校 2026-12-18 发现旧测试放过）",
        "whiteboard/web/static/css/app.css",
        ".mic { display: block;",
        "#toolbar .tool svg { translate: 5px 3px; }\n.mic { display: block;",
        ["tests/e2e/test_chrome.py::test_toolbar_icons_sit_in_the_middle_of_their_buttons"],
    ),
    Replay(
        "popover-real-touch",
        "笔粗细面板点空白处关不掉：真手指点下去落在 #base 上（独立审校 2026-12-18 发现旧测试放过）",
        "whiteboard/web/static/js/pkpicker.js",
        'if (!this._popKind || event.target.closest(".pk-picker, .pk-pop")) return;',
        'if (!this._popKind || event.target.id !== "stage") return;',
        ["tests/e2e/test_picker.py::test_a_tap_on_the_board_closes_the_size_popover_without_drawing"],
    ),
    Replay(
        "pan-full-redraw",
        "iPad 上拖动很卡：每帧拖动都整屏重画画布（用户 2026-12-18，backlog 028）",
        "packages/inksync/inksync/web/pad.js",
        """      onViewChange: () => {
        this.clampView();
        this.renderer.requestView();""",
        """      onViewChange: () => {
        this.clampView();
        this.renderer.requestFull();""",
        [
            "tests/e2e/test_pan_render.py::test_dragging_moves_the_drawn_ink_with_the_finger_without_repainting_each_frame"
        ],
    ),
    Replay(
        "shell-manual-update",
        "iPad 上找不到任何手动更新外壳的地方（用户 2026-12-21）",
        "whiteboard/web/static/js/ui-settings.js",
        """    if (inShell() && online) children.push(this.shellAppGroup());""",
        """    if (false) children.push(this.shellAppGroup());""",
        ["tests/e2e/test_chrome.py::test_the_ipad_app_can_be_updated_by_hand_from_the_connection_panel"],
    ),
    Replay(
        "picker-top-row",
        "iPad 笔具盘停在顶上时盖住左上角、右上角的按钮，右上角那组被挤到下面对不齐（用户 2026-12-21）",
        "whiteboard/web/static/js/pkpicker.js",
        """      if (this.dock === "top") return { x: (this.W - w) / 2, y: top, w, h, r };""",
        """      if (this.dock === "top") return { x: (this.W - w) / 2, y: 20, w, h, r };""",
        ["tests/e2e/test_picker.py::test_the_picker_stays_below_the_top_row_and_the_corner_buttons_never_move"],
    ),
    Replay(
        "finger-select-text",
        "iPad 上手指选不中文字框，没法删（用户 2026-12-21）",
        "whiteboard/web/static/js/text-tool.js",
        """    // 拿着别的工具时手指也能选中框（watchTaps），格式条照样出来，删除按钮在上面
    if (!target) {""",
        """    if (!target || !this.active) {""",
        ["tests/e2e/test_text.py::test_a_finger_tap_selects_a_box_with_any_tool_and_its_trash_deletes_it"],
    ),
    Replay(
        "cid-font-pdfium",
        "Mac 上导出的 PNG 里文字只剩几个「A」（苹方按 CID 编号，子集的 CID 和字形序号对不上）",
        "whiteboard/textpdf.py",
        "    _renumber_cids(font)\n",
        "",
        ["tests/test_textpdf.py::test_a_cid_keyed_font_draws_each_letter_with_its_own_glyph"],
    ),
    Replay(
        "mac-asleep-unnoticed",
        "如果电脑没开 ipad 上就卡死：Mac 睡着之后开着的白板发现不了（用户 2026-12-17，027）",
        "packages/inksync/inksync/web/net.js",
        "const SILENCE_LIMIT = 10000;",
        "const SILENCE_LIMIT = 600000;",
        ["tests/e2e/test_mac_offline.py::test_a_mac_that_goes_silent_is_noticed_and_the_ink_is_sent_when_it_is_back"],
    ),
    Replay(
        "mac-back-still-offline",
        "如果电脑没开 ipad 上就卡死：Mac 回来了，卡在一次没有回音的重连上（027）",
        "packages/inksync/inksync/web/net.js",
        "const CONNECT_TIMEOUT = 5000;",
        "const CONNECT_TIMEOUT = 600000;",
        ["tests/e2e/test_mac_offline.py::test_it_connects_soon_after_the_mac_is_back_even_in_the_middle_of_an_attempt"],
    ),
    Replay(
        "half-loaded-page-blank",
        "如果电脑没开 ipad 上就卡死：页面载入到一半 Mac 没了，一直空白（027）",
        "whiteboard/web/index.html",
        "  var STALL = 6000;",
        "  var STALL = 600000;",
        ["tests/e2e/test_mac_offline.py::test_a_page_that_stops_loading_halfway_says_so_and_comes_back_by_itself"],
    ),
    Replay(
        "same-box-two-devices",
        "两台设备同时改同一个文字框，后改的那台停在别人的样子上（027 的多设备测试）",
        "packages/inksync/inksync/web/pad.js",
        "        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));\n",
        "",
        ["tests/e2e/test_devices.py::test_two_devices_moving_the_same_box_at_once_agree_with_everyone"],
    ),
    Replay(
        "ack-before-earlier-op",
        "两台设备的改动挨得很近，有的设备收到的先后和 Mac 上的不一样（027 的多设备测试）",
        "packages/inksync/inksync/hub.py",
        "        await self._after_op(board_id, runtime, op, source=conn, ack=ack)\n",
        "        await conn.send(ack)\n        await self._after_op(board_id, runtime, op, source=conn)\n",
        [
            "packages/inksync/tests/test_protocol.py"
            "::test_every_connection_gets_acks_and_ops_in_the_order_they_were_applied"
        ],
    ),
]


def run(replay: Replay) -> str:
    path = ROOT / replay.file
    original = path.read_text(encoding="utf-8")
    if original.count(replay.old) != 1:
        return "过时"  # 代码改过了，这一条要跟着改
    try:
        path.write_text(original.replace(replay.old, replay.new), encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *replay.tests],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=900,
        )
    finally:
        path.write_text(original, encoding="utf-8")
    return "抓住" if done.returncode != 0 else "放过"


def main(argv: List[str]) -> int:
    wanted = [r for r in REPLAYS if not argv or any(a in r.id for a in argv)]
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", *sorted({r.file for r in wanted})],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        print(f"这些文件有没提交的改动，先提交或还原：\n{dirty}", file=sys.stderr)
        return 2
    bad = 0
    for replay in wanted:
        verdict = run(replay)
        bad += verdict != "抓住"
        print(f"{verdict}\t{replay.id}\t{replay.bug}", flush=True)
    print(f"{len(wanted) - bad}/{len(wanted)} 条被测试抓住")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
