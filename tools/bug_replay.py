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
        "command-0-fits",
        "缩放菜单写着「实际大小 ⌘0」，按 ⌘0 却把内容铺满窗口（2026-12-23 核对文档时发现）",
        "whiteboard/web/static/js/app.js",
        "        this.actualSize(); // 和缩放菜单里「实际大小 ⌘0」一样\n",
        "        this.fit();\n        this.syncZoom();\n",
        ["tests/e2e/test_mac_bar.py::test_command_0_is_actual_size_as_the_zoom_menu_says"],
    ),
    Replay(
        "page-field-keeps-old",
        "Mac 导出对话框里点一下页码框再打字，接在原来的页码后面（2026-12-22 审校）",
        "whiteboard/web/static/js/ui-export.js",
        "      event.preventDefault();\n      if (document.activeElement === this.pageField) enter();\n",
        "      if (document.activeElement === this.pageField) enter();\n",
        ["tests/e2e/test_mac_export.py::test_clicking_the_page_field_switches_to_it_and_typing_replaces"],
    ),
    Replay(
        "keys-behind-library",
        "白板库开着时按 ⌘Z、⌫，改的是后面看不见的笔迹（2026-12-22 审校）",
        "whiteboard/web/static/js/app.js",
        "event.defaultPrevented || this.ui.gallery || dialogOpen()",
        "dialogOpen()",
        ["tests/e2e/test_keys_behind.py::test_undo_in_the_library_leaves_the_ink_behind_it_alone"],
    ),
    Replay(
        "key-that-closed-library",
        "按 Esc 关上白板库，那一下又落到白板上，把选中的取消了（2026-12-22 审校）",
        "whiteboard/web/static/js/app.js",
        "event.defaultPrevented || this.ui.gallery",
        "this.ui.gallery",
        ["tests/e2e/test_keys_behind.py::test_delete_in_the_library_does_not_delete_the_ink_selected_behind_it"],
    ),
    Replay(
        "keys-behind-question",
        "确认框开着按回车，打开了后面白板库里选中的白板（2026-12-22 审校）",
        "whiteboard/web/static/js/ui-boards.js",
        " || menuOpen() || dialogOpen()) return;",
        " || menuOpen()) return;",
        ["tests/e2e/test_keys_behind.py::test_a_question_keeps_the_keys_from_the_library_behind_it"],
    ),
    Replay(
        "rename-lost-on-broadcast",
        "改白板名改到一半，别的设备动了名单，打的字没了（2026-12-22 审校）",
        "whiteboard/web/static/js/ui-boards.js",
        'this.renameText ?? (board.name || "")',
        'board.name || ""',
        ["tests/e2e/test_keys_behind.py::test_a_half_typed_name_survives_a_change_made_on_another_device"],
    ),
    Replay(
        "rename-cuts-off-ime",
        "改名时输入法还在选词，别的设备动了名单，选词被打断（2026-12-22 审校）",
        "whiteboard/web/static/js/ui-boards.js",
        "if (this.composing) this.boardsStale = true;\n    else if",
        "if",
        ["tests/e2e/test_keys_behind.py::test_picking_characters_is_not_cut_off_by_another_device"],
    ),
    Replay(
        "lasso-ignores-lock",
        "圈选能挪走、删掉别的设备正在编辑的文字框（2026-12-22 审校）",
        "whiteboard/web/static/js/lasso.js",
        "      return !other;\n",
        "      return true;\n",
        ["tests/e2e/test_keys_behind.py::test_a_loop_leaves_out_the_box_someone_else_is_typing_in"],
    ),
    Replay(
        "keys-behind-export",
        "Mac 导出对话框开着时按 ⌘Z，撤销的是后面白板上看不见的笔迹（025 第四步）",
        "whiteboard/web/static/js/ui-export.js",
        "        if (this.desk) event.stopPropagation();\n",
        "",
        ["tests/e2e/test_mac_export.py::test_shortcuts_do_not_reach_the_board_behind_the_dialog"],
    ),
    Replay(
        "keys-behind-import",
        "Mac 导入对话框开着时按 ⌘Z，撤销的是后面白板上看不见的笔迹（025 第四步）",
        "whiteboard/web/static/js/ui-import.js",
        "        // 和导出对话框一样：后面的白板不收快捷键\n        event.stopPropagation();\n",
        "",
        ["tests/e2e/test_mac_export.py::test_shortcuts_do_not_reach_the_board_behind_the_import_dialog"],
    ),
    Replay(
        "adjust-veil-over-bar",
        "Mac 深色外观下调整页框时，顶栏被蒙成灰白色（025 第四步）",
        "whiteboard/web/static/css/app.css",
        ':root[data-chrome="bar"] .export-veil { clip-path: inset(var(--top-inset) 0 0 0); }',
        "",
        ["tests/e2e/test_mac_export.py::test_adjusting_the_pages_leaves_the_title_bar_as_it_is"],
    ),
    Replay(
        "settings-foot-misaligned",
        "Mac 白板设置最下面「所有设置…」比旁边的「清空白板…」偏上（025 第三步）",
        "whiteboard/web/static/css/app.css",
        ':root[data-chrome="bar"] :is(.panel, .lib-settings) .link { align-self: center;',
        ':root[data-chrome="bar"] :is(.panel, .lib-settings) .link { align-self: flex-start;',
        ["tests/e2e/test_mac_panels.py::test_clear_board_and_all_settings_sit_on_one_line"],
    ),
    Replay(
        "back-under-zoom-light",
        "Mac 白板库的返回按钮压在绿色窗口按钮上（2026-12-22 测试 Mac 上测出来的）",
        "whiteboard/web/static/css/app.css",
        ".lib-side-top { padding-left: calc(var(--lights) + 18px); }",
        ".lib-side-top { padding-left: calc(var(--lights) - 4px); }",
        ["tests/e2e/test_mac_library.py::test_the_back_button_sits_beside_the_window_buttons"],
    ),
    Replay(
        "panel-over-dialog",
        "Mac 面板开着时拖一个文件进来，面板浮在导入对话框上面（025 第三步）",
        "whiteboard/web/static/css/app.css",
        "  z-index: 1; /* 和选项条一样，在白板库（2）和对话框（3）下面；它在页面里排在选项条后面，压得住选项条 */",
        "  z-index: 6;",
        ["tests/e2e/test_mac_panels.py::test_a_dialog_covers_an_open_panel"],
    ),
    Replay(
        "menu-reopens",
        "Mac 缩放菜单开着时再点一次百分比，关了马上又弹出来（025 第三步）",
        "whiteboard/web/static/js/ui-menu.js",
        "  if (toggle && open && open.anchor === at) {",
        "  if (false) {",
        ["tests/e2e/test_mac_panels.py::test_a_second_click_on_the_button_closes_its_menu"],
    ),
    Replay(
        "strip-over-library",
        "Mac 打开白板库或对话框，颜色条还浮在上面（2026-12-22 测试 Mac 上测出来的）",
        "whiteboard/web/static/css/app.css",
        "  z-index: 1; /* 和笔具盘一样，在白板库（2）和对话框（3）下面 */",
        "  z-index: 5;",
        ["tests/e2e/test_mac_bar.py::test_the_strip_does_not_float_over_the_library_or_a_dialog"],
    ),
    Replay(
        "export-missing-glyphs",
        "导出的 PDF 和 PNG 里 ⇒ ⊂ ✓ 和韩文是空白（2026-12-22 测试 Mac 上测出来的）",
        "whiteboard/textpdf.py",
        "    face = _substitute(ch, bold)\n",
        "    face = None\n",
        ["tests/test_textpdf.py"],
    ),
    Replay(
        "icon-misaligned",
        "Mac 工具栏的图标没对齐（025，荧光笔往下偏）",
        "whiteboard/web/static/js/mac-chrome.js",
        '"M7.5 11.6h7v8.1l-7-2.5z"',
        '"M7.5 11.6h7v12.1l-7-2.5z"',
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
        "typing-frame",
        "文字框编辑的时候有框，不优雅（025，用户 2026-12-21）",
        "whiteboard/web/static/js/text-tool.js",
        "if (this.desk || session.stroke.aw) {",
        "if (session.stroke.aw) {",
        ["tests/e2e/test_mac_select.py::test_typing_in_a_dragged_box_shows_only_the_caret"],
    ),
    Replay(
        "format-bar-top",
        "文字框靠近屏幕顶边时，格式条盖住 iPad 左上角的返回按钮（审校 029 补测试时发现）",
        "whiteboard/web/static/js/text-format.js",
        "if (fits(above)) return above;",
        "if (above >= 8) return above;",
        ["tests/e2e/test_text.py::test_the_format_bar_never_covers_the_buttons_at_the_top_of_the_ipad"],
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
        "        await self._after_ops(board_id, runtime, ops, source=conn, ack=ack)\n",
        "        await conn.send(ack)\n        await self._after_ops(board_id, runtime, ops, source=conn)\n",
        [
            "packages/inksync/tests/test_protocol.py"
            "::test_every_connection_gets_acks_and_ops_in_the_order_they_were_applied"
        ],
    ),
    Replay(
        "asleep-device-blocks-others",
        "一台设备睡着了，发给它的东西堆着，别的设备跟着断线（2026-12-22 审 027 时发现）",
        "packages/inksync/inksync/hub.py",
        "timeout=SLOW_SEND)",
        "timeout=None)",
        ["packages/inksync/tests/test_protocol.py::test_a_device_that_stopped_reading_does_not_hold_up_the_others"],
    ),
    Replay(
        "lights-jump-on-appearance",
        "Mac 开着时切换深浅外观，红绿灯跳到窗口顶边、被切掉一半（2026-12-22 在测试 Mac 上测出来的）",
        "whiteboard/titlebar.py",
        "        def moved(_note: Any) -> None:\n",
        "        def moved(_note: Any) -> None:\n            return\n",
        ["tests/test_titlebar.py::test_the_lights_go_back_when_the_system_moves_them"],
    ),
    Replay(
        "bright-corner-behind-dialogs",
        "Mac 上打开对话框时，窗口左上角留着一小块没压暗的亮边（2026-12-22 在测试 Mac 上测出来的）",
        "whiteboard/titlebar.py",
        "                view.setHidden_(True)\n",
        "                pass\n",
        ["tests/test_titlebar.py::test_the_system_outline_is_hidden"],
    ),
    # ---- 以下是独立审校 2026-12-18 改坏过、当时测试放过去的地方（docs/backlog/029-test-audit-1218.md）
    Replay(
        "remote-update-redraw",
        "收到别的设备的更新不重画：另一台还画在老位置（审校 14）",
        "packages/inksync/inksync/web/pad.js",
        """        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));
        this.renderer.requestFull();""",
        """        if (!context.local) this.keepPending((op.strokes || []).map((s) => s && s.id));""",
        [
            "tests/e2e/test_sync_on_screen.py::test_ink_moved_with_the_lasso_leaves_its_old_place_on_the_other_screen",
            "tests/e2e/test_sync_on_screen.py::test_a_moved_text_box_leaves_its_old_place_on_the_other_screen",
        ],
    ),
    Replay(
        "text-never-bold",
        "屏幕上的文字永远不加粗（审校 9）",
        "packages/inksync/inksync/web/text.js",
        "      ctx.font = fontFor(fs, run.bold);",
        "      ctx.font = fontFor(fs, false);",
        ["tests/e2e/test_sync_on_screen.py::test_bold_text_is_drawn_heavier_on_both_screens"],
    ),
    Replay(
        "text-always-black",
        "屏幕上的文字永远是黑色：红字不红，深色页上的白字消失（审校 10）",
        "packages/inksync/inksync/web/text.js",
        '  ctx.fillStyle = stroke.color || "#1b1b1f";',
        '  ctx.fillStyle = "#1b1b1f";',
        ["tests/e2e/test_sync_on_screen.py::test_text_turned_red_is_red_on_the_other_screen"],
    ),
    Replay(
        "text-white-on-dark",
        "深色页上的白字画成黑的，看不见（审校 10）",
        "packages/inksync/inksync/web/text.js",
        '  ctx.fillStyle = stroke.color || "#1b1b1f";',
        '  ctx.fillStyle = "#1b1b1f";',
        ["tests/e2e/test_sync_on_screen.py::test_white_text_on_a_dark_page_can_be_read_on_the_other_screen"],
    ),
    Replay(
        "deleted-page-still-drawn",
        "删掉的空白页还画在屏幕上：页面层和画布没跟着变（审校 4）",
        "whiteboard/doc_pages.py",
        """    del sources[index]
    return _with_doc(meta, {**doc, "pages": pages, "src": sources}), kept""",
        """    del sources[index]
    new = _with_doc(meta, {**doc, "pages": pages, "src": sources})
    return {**new, "layers": meta["layers"], "canvas": meta["canvas"]}, kept""",
        [
            "tests/e2e/test_pages_on_screen.py::test_a_deleted_blank_page_is_gone_from_the_screen_and_the_ink_stays_on_its_page"
        ],
    ),
    Replay(
        "ink-left-behind",
        "删掉空白页后，后面几页的笔迹没有跟着往上挪（审校 5，当时只有单元测试抓住）",
        "whiteboard/doc_pages.py",
        "kept.append(_shift(stroke, -dy) if owner > index else stroke)",
        "kept.append(stroke)",
        [
            "tests/e2e/test_pages_on_screen.py::test_a_deleted_blank_page_is_gone_from_the_screen_and_the_ink_stays_on_its_page"
        ],
    ),
    Replay(
        "jump-no-redraw",
        "跳到其他设备在看的地方之后不重画：iPad 屏幕中间还是白的（审校 6）",
        "packages/inksync/inksync/web/pad.js",
        """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();
      this.renderer.requestView();""",
        """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();""",
        ["tests/e2e/test_pages_on_screen.py::test_go_draws_what_the_mac_is_looking_at_on_the_ipad"],
    ),
    Replay(
        "jump-no-redraw-page",
        "Mac 点「前往」跳到 iPad 在看的那一页，屏幕没有重画（审校 6）",
        "packages/inksync/inksync/web/pad.js",
        """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();
      this.renderer.requestView();""",
        """      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();""",
        ["tests/e2e/test_pages_on_screen.py::test_go_draws_the_page_the_ipad_was_swiped_to_on_the_mac"],
    ),
    Replay(
        "lasso-duplicate-on-top",
        "套索复制的那份和原来叠在一起，看不出来（审校 13）",
        "whiteboard/web/static/js/lasso.js",
        "const DUPLICATE_PX = 24;",
        "const DUPLICATE_PX = 0;",
        ["tests/e2e/test_lasso_on_screen.py::test_a_duplicate_is_drawn_beside_the_original_not_on_top_of_it"],
    ),
    Replay(
        "lasso-pick-threshold",
        "套索圈中的门槛从一半改成两成（审校 15）",
        "packages/inksync/inksync/web/selection.js",
        "export const PICK_FRACTION = 0.5;",
        "export const PICK_FRACTION = 0.2;",
        ["tests/e2e/test_lasso_on_screen.py::test_a_loop_takes_a_stroke_when_more_than_half_of_it_is_inside"],
    ),
    Replay(
        "lasso-scale-center",
        "套索拖角以中心缩放，对角也跟着动（审校 16）",
        "whiteboard/web/static/js/lasso.js",
        "const anchor = corners[3 - hit];",
        "const anchor = [(corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2];",
        ["tests/e2e/test_lasso_on_screen.py::test_the_opposite_corner_stays_put_while_a_corner_is_dragged"],
    ),
    Replay(
        "lasso-paste-spot",
        "⌘V 不贴在指针处，贴到屏幕中间（审校 029 第 4 项）",
        "whiteboard/web/static/js/lasso.js",
        "this.pasteAt(this.mouseAt ? this.toWorld(...this.mouseAt) : this.app.viewCenter(), false);",
        "this.pasteAt(this.app.viewCenter(), false);",
        ["tests/e2e/test_lasso_on_screen.py::test_command_v_pastes_under_the_pointer"],
    ),
    Replay(
        "lasso-finger-loop",
        "打开手指书写之后，手指还是圈不了（审校 029 第 7 项）",
        "whiteboard/web/static/js/lasso.js",
        'if (type === "touch" && !this.input.fingerDraw) {',
        'if (type === "touch") {',
        ["tests/e2e/test_lasso_on_screen.py::test_a_finger_draws_the_loop_when_draw_with_finger_is_on"],
    ),
    Replay(
        "lasso-paste-other-board",
        "换一块白板之后剪贴板就空了，粘不过去（审校 029 第 7 项）",
        "whiteboard/web/static/js/lasso.js",
        "if (this.boardId !== app.state.id) this.clear();",
        "if (this.boardId !== app.state.id) this.clear(), (this.clipboard = null);",
        ["tests/e2e/test_lasso_on_screen.py::test_ink_copied_on_one_board_pastes_on_another"],
    ),
    Replay(
        "lasso-undo-redraw",
        "撤销套索的缩放之后屏幕不重画（审校 029 第 7 项）",
        "packages/inksync/inksync/web/pad.js",
        """      this.sendOp({ op: "update", strokes }, before);
      this.renderer.requestFull();""",
        '      this.sendOp({ op: "update", strokes }, before);',
        ["tests/e2e/test_lasso_on_screen.py::test_each_lasso_action_is_undone_in_one_step"],
    ),
    Replay(
        "export-no-pressure",
        "导出时钢笔不看压感，整笔一样粗（审校 3）",
        "whiteboard/inkpdf.py",
        "return half * (PEN_FLOOR + (1 - PEN_FLOOR) * pen_force(pressure) ** PEN_GAMMA)",
        "return half",
        ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"],
    ),
    Replay(
        "export-highlighter-solid",
        "导出的荧光笔不透明，盖住底下的字（审校 029 第 5 项）",
        "whiteboard/inkpdf.py",
        '"highlighter": 0.3}',
        '"highlighter": 1.0}',
        ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"],
    ),
    Replay(
        "export-ignores-eraser",
        "像素橡皮擦掉的地方导出后又出来了（审校 029 第 5 项）",
        "whiteboard/inkpdf.py",
        'chains = stroke.get("m") or []',
        "chains = []",
        ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"],
    ),
    Replay(
        "export-never-bold",
        "导出的 PDF 里文字永远不加粗（审校 11）",
        "whiteboard/textpdf.py",
        "for run_start, run_end, bold in runs(stroke, start, end):",
        "for run_start, run_end, bold in ((a, b, False) for a, b, _ in runs(stroke, start, end)):",
        ["tests/e2e/test_export_pens_on_screen.py::test_bold_text_is_bold_in_the_export"],
    ),
    Replay(
        "resize-observer-gone",
        "窗口变了却没收到 resize 时，画面不会自己改对（审校 7）",
        "packages/inksync/inksync/web/pad.js",
        "if (observer) observer.observe(this.renderer.base);",
        "",
        ["tests/e2e/test_resize_guards.py::test_the_screen_is_redrawn_at_the_new_size_without_touching_it"],
    ),
    Replay(
        "stale-canvas-gone",
        "落笔时发现画布大小不对，却不改（审校 8）",
        "packages/inksync/inksync/web/pad.js",
        """        reportError("pad 落笔时画布大小不对", stale);
        this.renderer.resize();""",
        """        reportError("pad 落笔时画布大小不对", stale);
""",
        ["tests/e2e/test_resize_guards.py::test_pen_down_repairs_the_canvas_when_nothing_reported_the_resize"],
    ),
    Replay(
        "diagnostics-not-logged",
        "页面报来的诊断没有写进 Mac 的日志（审校 029 第 6 项）",
        "whiteboard/server.py",
        'log.warning("[诊断] %s", json.dumps(fields, ensure_ascii=False)[:1500])',
        "pass",
        ["tests/e2e/test_resize_guards.py::test_the_screen_is_redrawn_at_the_new_size_without_touching_it"],
    ),
    Replay(
        "text-erased-with-ink",
        "像素橡皮擦掉写在字上的笔迹，屏幕上的字也没了（审校 029 补测试时发现）",
        "packages/inksync/inksync/web/renderer.js",
        """    if (isText(stroke)) texts.push(stroke);
    if (!masked) continue;""",
        "    if (!masked) continue;",
        ["tests/e2e/test_text_on_screen.py::test_the_eraser_takes_the_ink_and_leaves_the_text"],
    ),
    Replay(
        "text-object-eraser",
        "整笔橡皮碰到文字框会把字删掉（审校 029 第 7 项）",
        "packages/inksync/inksync/web/stroke.js",
        "  if (isText(stroke)) return false; // 橡皮不擦文字框：删字用文字框自己的删除",
        "  if (isText(stroke)) return true;",
        ["tests/e2e/test_text_on_screen.py::test_the_eraser_takes_the_ink_and_leaves_the_text"],
    ),
    Replay(
        "text-side-west",
        "拖文字框的左边，宽度不变（审校 029 第 7 项）",
        "whiteboard/web/static/js/text-tool.js",
        'if (handle.includes("w")) x0 = Math.min(px, x1 - minWidth);',
        "",
        ["tests/e2e/test_text_on_screen.py::test_dragging_a_side_changes_the_width_and_rewraps_the_text"],
    ),
    Replay(
        "text-side-east",
        "拖文字框的右边，宽度不变（审校 029 第 7 项）",
        "whiteboard/web/static/js/text-tool.js",
        'if (handle.includes("e")) x1 = Math.max(px, x0 + minWidth);',
        "",
        ["tests/e2e/test_text_on_screen.py::test_dragging_a_side_changes_the_width_and_rewraps_the_text"],
    ),
    Replay(
        "text-command-minus",
        "打字时按 ⌘− 字反而变大（审校 029 第 7 项）",
        "whiteboard/web/static/js/text-tool.js",
        """        event.preventDefault();
        this.stepSize(-1);""",
        """        event.preventDefault();
        this.stepSize(1);""",
        ["tests/e2e/test_text_on_screen.py::test_command_plus_and_minus_change_the_size_on_both_screens"],
    ),
    Replay(
        "text-cut-without-copy",
        "右键剪切文字之后粘不出来（审校 029 第 7 项）",
        "whiteboard/web/static/js/text-tool.js",
        'if (action === "copy" || action === "cut") lasso.copyStrokes([stroke]);',
        'if (action === "copy") lasso.copyStrokes([stroke]);',
        ["tests/e2e/test_text_on_screen.py::test_right_click_cut_or_copy_text_and_paste_it"],
    ),
    Replay(
        "format-bar-off-screen",
        "文字框贴着屏幕顶边时，格式条跑出屏幕（审校 029 第 7 项）",
        "whiteboard/web/static/js/text-format.js",
        "if (fits(above)) return above;",
        "return above;",
        ["tests/e2e/test_text_on_screen.py::test_the_format_bar_goes_below_a_box_at_the_top_of_the_screen"],
    ),
    Replay(
        "edit-lock-stuck",
        "编辑文字的设备没声没响地掉线，别的设备要等半分钟才能改（审校 029 补测试时发现）",
        "whiteboard/hub.py",
        "EDITING_TTL = 10.0",
        "EDITING_TTL = 300.0",
        ["tests/e2e/test_edit_lock.py::test_a_device_that_silently_drops_off_gives_up_the_lock_within_ten_seconds"],
    ),
    Replay(
        "edit-lock-lost",
        "编辑时停下来想一会儿，文字框就被别的设备抢走（审校 029 补测试时发现）",
        "whiteboard/web/static/js/app.js",
        """        this.editReport = setInterval(() => {
          this.viewSent = null;
          this.reportView();
        }, EDIT_REPORT_MS);""",
        "        this.editReport = 0;",
        ["tests/e2e/test_edit_lock.py::test_a_device_that_silently_drops_off_gives_up_the_lock_within_ten_seconds"],
    ),
    Replay(
        "late-ink-denied",
        "iPad 断线时写的字，Mac 换了白板之后被拒收（033 的 A2）",
        "whiteboard/hub.py",
        "        # 还在路上的照样收，不然就悄悄没了（docs/backlog/033 的 A2）\n        return True\n",
        "        return False\n",
        ["tests/e2e/test_lost_ink.py::test_ink_written_offline_reaches_its_board_after_the_mac_moved_on"],
    ),
    Replay(
        "late-ink-after-restart",
        "断线期间 Mac 上的应用重开过，断线时写的字照样被拒收（033 的 A2）",
        "packages/inksync/inksync/hub.py",
        '        return hmac.compare_digest(signature.encode("utf-8"), expected.encode("utf-8"))\n',
        "        return False\n",
        ["tests/e2e/test_lost_ink.py::test_ink_written_offline_survives_a_restart_of_the_mac_app"],
    ),
    Replay(
        "refused-ink-dropped",
        "Mac 不收的笔迹从待发队列里悄悄删掉（033 的 A2）",
        "packages/inksync/inksync/web/net.js",
        "    const held = !!item && !!msg.rejected && this._hold(item, msg.rejected);\n",
        "    const held = false;\n",
        ["tests/e2e/test_lost_ink.py::test_ink_the_mac_refuses_is_kept_and_said_and_sent_later"],
    ),
    Replay(
        "ink-half-stroke-moves",
        "iPad 写到一半，Mac 换了白板，这一笔落到新白板上（033 的 A1）",
        "packages/inksync/inksync/web/pad.js",
        "next !== this.state.id && this.input.busy()",
        "false",
        ["tests/e2e/test_lost_ink.py::test_a_stroke_in_progress_stays_on_its_board_when_the_mac_changes_boards"],
    ),
    Replay(
        "ink-text-moves",
        "iPad 正在打字，Mac 换了白板，字落到新白板上（033 的 A1）",
        "whiteboard/web/static/js/text-tool.js",
        'app.on("leave", () => this.finish());',
        'app.on("meta", () => this.finish());',
        ["tests/e2e/test_lost_ink.py::test_text_being_typed_stays_on_its_board"],
    ),
    Replay(
        "ink-big-undo",
        "3000 笔清空后撤销，服务端和 iPad 上只有 2000 笔（033 的 A3；前端分批）",
        "packages/inksync/inksync/web/ops.js",
        "const MAX_STROKES = 1000;",
        "const MAX_STROKES = 1e9;",
        ["tests/e2e/test_lost_ink.py::test_undoing_a_big_clear_also_works_with_an_older_mac_app"],
    ),
    Replay(
        "ink-big-undo-server",
        "3000 笔清空后撤销，服务端和 iPad 上只有 2000 笔（033 的 A3；服务端截断，旧页面不会分批）",
        "packages/inksync/inksync/hub.py",
        """            valid = 0
            for item in raw["strokes"]:
                stroke = models.sanitize_stroke(item)
                if stroke is None:
                    continue
                valid += 1
                if stroke["id"] in self.strokes:""",
        """            valid = 0
            for item in raw["strokes"][:2000]:
                stroke = models.sanitize_stroke(item)
                if stroke is None:
                    continue
                valid += 1
                if stroke["id"] in self.strokes:""",
        ["packages/inksync/tests/test_protocol.py::test_an_operation_on_many_strokes_is_applied_whole"],
    ),
    Replay(
        "offline-text-deleted",
        "断线时在文字框里写的字，框被别的设备删了就没了",
        "packages/inksync/inksync/latetext.py",
        "        elif current is None:\n            if wrote:\n",
        "        elif current is None:\n            if False:\n",
        ["tests/e2e/test_offline_text.py::test_words_written_offline_survive_the_box_being_deleted"],
    ),
    Replay(
        "offline-text-overwrites",
        "断线时的旧改动连上后盖掉别的设备后写的字",
        "packages/inksync/inksync/latetext.py",
        'elif current.get("x") in (before, stroke["x"]):',
        "elif current is not None:",
        ["tests/e2e/test_offline_text.py::test_words_written_on_both_sides_are_both_kept"],
    ),
    Replay(
        "offline-text-comes-back",
        "新建文字框的回执没到就断线，期间框被删掉，重连后又回来了",
        "packages/inksync/inksync/hub.py",
        'message["applied"] = [cid for cid in pending if isinstance(cid, str) and cid in self._applied]',
        'message["applied"] = []',
        ["tests/e2e/test_offline_text.py::test_a_deleted_box_does_not_come_back_when_its_receipt_was_lost"],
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
