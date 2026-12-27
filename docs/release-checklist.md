English | [简体中文](release-checklist.zh-CN.md)

# Release Checklist

Run this checklist on real devices before turning a prerelease into a release.

CI runs only Chromium and WebKit on Linux. Apple Pencil input, iPadOS Safari, the iPad shell, and the packaged `.app` can be verified only on real devices.

## 0. Before upgrading

- [ ] On the Mac, run `python tools/check_boards.py`. The last line of the output must be “全部白板都能完整读出。” (All boards can be read completely.)

> **Warning**
> If any board would open as a read-only board, do not upgrade. Send the output to the developer first.

## 1. Mac

### Upgrade

- [ ] Install the prerelease and open it for the first time. The storage directory contains `backups/upgrade/<time>_<old version>_to_<new version>/` with `boards/` inside, plus whichever of `index.json` (when upgrading from 1.0.x), `index.sqlite`, `space.json`, `spaces/` and `docs/` (with document boards) exist.
- [ ] The backup can be restored: copy its whole content into an empty folder and select that folder in “白板设置” (Board settings) → “存储位置” (Storage). A regular board and a document board open with their ink and PDF pages. Then switch back. If content is missing, send the log file and a screenshot of the backup folder.
- [ ] On an exFAT disk: put the storage directory on an exFAT disk (a USB drive or a disk image), import a PDF downloaded with a browser, and open the directory with two other versions. `backups/originals/` contains the PDF, each backup in `backups/upgrade/` has an `originals.json` that lists it, and no folder that starts with `.partial-` or `.deleting-` is left. If the result differs, send the log file and a list of the files in `backups/`.
- [ ] The backup does not take up a full copy: compare the free space reported by `df -k ~` before and after the upgrade. It shrinks by much less than the size of `docs/` (APFS clones and hard links; Finder shows the full size of each backup and cannot be used here). If it shrinks by a full copy, send the log file and the format of the disk.
- [ ] When upgrading from 1.0.x: the storage directory has `index.sqlite` and `space.json`, and `index.json` is renamed to `index.v1.json`; boards created by apps in 1.0.x are in `spaces/<app name>/` and open read-only from that app's row under “应用” (Apps) in the library sidebar.
- [ ] “关于白板” (About; menu bar “白板” → “关于白板”) shows the new version number, including the `-rc` suffix.
- [ ] All existing boards are present, with the same content, folders, and order as before the upgrade. Opening several of them shows no read-only notice.

### Drawing and editing

- [ ] Drawing with the mouse, undo, and redo work. “清空白板” (Clear board) asks for confirmation before clearing.
- [ ] Top bar: a solid bar; the window buttons, Library and the board name on the left, the tools with undo and redo in the middle, and zoom with the three buttons on the right sit on one center line. The six tool icons look the same size and line up, and the gray hover background sits exactly around each icon. Resting the pointer on a button shows its name and shortcut under it; pressing V P M H E T chooses the matching tool (not while typing in a text box). With a pen chosen, colors and widths are under the tools, each of the three pens keeps its own color and its tip in the bar shows it; with the eraser chosen, the two kinds of eraser. Make the window as narrow as it goes: zoom keeps only the percentage and nothing in the bar overlaps. Double-clicking an empty part of the bar zooms the window, and dragging it moves the window. If an icon looks off, a hover background is misaligned or a letter does nothing, send a screenshot and say which button or key.
- [ ] The object eraser and the pixel eraser both erase. Undo restores the erased strokes.
- [ ] Create an infinite board and a note board. Drag a PDF into the window to create a document board, write on the PDF, and export it.
- [ ] Drag a PDF of several pages into the window: the import dialog shows a thumbnail of every page. Type `2-3`, tick “每页后面加一页空白” (add a blank page after each page) and import: the board has 4 pages, original page 2, a blank page, page 3, a blank page. Right-click a blank page → “删除这一空白页” asks first and then removes it. Export to PDF: the PDF has the same pages, and the remaining blank page carries the board's background pattern. If the thumbnails stay empty or the pages differ, send a screenshot and the log file.
- [ ] Move the window partly off screen and import a PDF of several pages: dragging the dimmed area behind the import dialog moves the window, and clicking it does not close the dialog. If it does not move or the dialog closes, send a screen recording.
- [ ] Export dialog (Mac): the pages are on the left, each selected page with a blue ring; on the right every name sits on the same center line as its control. Click 纸张 (Paper): the menu opens above the dialog, Esc closes the menu first and the dialog on the second press. The format row does not move when switching between PDF and PNG. Look at it again in the dark appearance. If something is not aligned, covered or hard to read, send a screenshot.
- [ ] Export (导出): export a PDF and a PNG with two pages selected. The save dialog suggests a name ending in `.pdf` or `.zip`, and the saved files open in Preview. If not, send the log file (白板 menu → 关于白板 → 日志文件) and the suggested name.
- [ ] Export → 调整: drag a page frame with the trackpad and resize it by a corner; panning with two fingers moves the board, not the frame. If a frame does not follow, send a screen recording.
- [ ] Text: press `T`, click the board and type “牛顿第二定律 F = ma”, press return and type another line, select a few characters and press ⌘B, then press Esc; use the strip under the tools to change the size step and the color. Then drag a box diagonally and type a long paragraph: it wraps at the box edge. While typing there is only the caret and no frame; the thin blue frame with four corner dots appears after Esc. Clicking a color in the strip while typing does not end the editing, and the caret stays in the text. Export a PDF and open it in Preview: the text has the same position, size and line breaks as on screen, can be selected and copied as the original characters, and a search for “定律” finds it. If text is missing, misplaced or copies as garbage, send the exported PDF, a screenshot of the screen and the log line containing `textpdf.font_chain`.
- [ ] Exporting characters PingFang lacks (this only shows on a Mac): with the text tool, type two lines of “한국어 ⇒ ⊂ ✓”, select the second line and press ⌘B to make it bold, then press Esc. Export a PDF and a PNG and compare both with the screen in Preview: every character of both lines is there, without boxes or blanks, with the same shapes, and the second line is bolder than the first in both files. If something differs, send the two exported files, a screenshot of the screen and the log lines containing `textpdf`.
- [ ] Exporting color emoji (this only shows on a Mac): with the text tool, type a line “a😀👍🏽🇨🇳👨‍👩‍👧1️⃣b”, press Esc, and type it again in another size. Export a PDF and a PNG and compare both with the screen in Preview: every emoji is there with the same colors, size and position, and the letters after it have not moved; the line copied from the PDF pastes as the original. If something differs, send the two exported files, a screenshot of the screen and the log lines containing `emoji`.
- [ ] Export → WBZ: the save dialog suggests `<board name>.wbz`. Save it outside the storage directory, then double-click the saved file in Finder: the app opens it as a new board with the same content. If the name is wrong or the board does not open, send the log file and the saved `.wbz`.
- [ ] Pictures (in the installed Mac app window; a browser does not replace it): copy a picture in Preview, go back to a document board and press ⌘V; then drag a HEIC photo taken in portrait from Finder onto the page. Both appear on the page, the right way up and selected, and no new board is created. Drag the right edge to crop, then press ⌘Z to undo. If a picture is missing, turned, or opens a new board, send a screenshot and the log.
- [ ] Pictures: in the Mac window, copy a picture that is on the page and press ⌘V twice without moving the pointer. Three pictures are visible, each a little apart from the others. While a HEIC file is dragged from Finder over the page, the hint says it will be placed on the page; after dropping it, it is on the page and no new board is created.
- [ ] Pictures: back up a board with pictures to a USB drive formatted as exFAT, then import it from the drive. The pictures are there, not gray boxes. Otherwise send the log.
- [ ] Picture groups: select a picture and a line of text next to it and press ⌘G. They move together; after a double click on one of them, only that one moves; after ⇧⌘G each moves alone. Otherwise send a screenshot.

### Window

- [ ] The title bar shows the board name on the left; when the board is in a folder, the folder's name is under it, otherwise only the board name is there.
- [ ] Title bar: the three window buttons (close, minimize, zoom) are at the left end of the top bar, on the same center line as the bar's buttons, in the editor and in the library. Clicking the top bar or the library's top bar does not move the window; dragging an empty part of it moves the window smoothly; double-clicking an empty part zooms the window. Every button in the top bar can be clicked, including 白板库 next to the window buttons. After resizing the window and after leaving full screen, the window buttons are back in place; in full screen the bar has no gap on the left. If the window jumps, a button cannot be clicked or the window buttons are misplaced, send a screen recording and the lines of the log file that start with `titlebar`.
- [ ] Zoom: clicking “放大” (Zoom in) and “缩小” (Zoom out), and pinching on the trackpad, change the percentage on the right of the top bar; clicking the percentage opens a menu, and “实际大小” (Actual size) there returns to `100%`. If the percentage does not change or does not match the zoom, send a screenshot.
- [ ] Menus and panels: the zoom menu, “颜色与粗细” (Color and width, on touch devices), “白板设置” (Board settings) and “连接其他设备” (Connect other devices) each close when clicking anywhere outside them, and the click also reaches what was under it. If one stays open, send a screenshot and say which one.
- [ ] Look of the panels: click the zoom percentage, “连接其他设备” (Connect other devices) and “白板设置” (Board settings) in turn. Each has a solid background with nothing showing through, its button stays pressed while it is open, and a second click closes it. In board settings every group is a light gray card, and “清空白板…” (Clear board…) and “所有设置…” (All settings…) sit on one line. Repeat with the system in dark appearance. If text is cut off or misaligned, or the background is transparent, send a screenshot.
- [ ] Connect iPad: open “连接其他设备” (Connect other devices) and scan the QR code in the panel with the iPad's own Camera app. Safari opens this board, at the address shown in the panel. After “在 iPad 上安装白板” (Install on iPad), scanning again opens the shell install page. The code is smaller while an iPad is connected and must still scan. If it does not scan or the address is wrong, send a screenshot of the panel and the address the iPad opened.
- [ ] When the iPad opens the board, the Mac window shows “iPad 已连接” (iPad connected), the “连接其他设备” icon turns blue, and the panel lists the iPad under “已连接” (Connected). After the page is closed on the iPad (or its Wi-Fi is turned off), “iPad 已断开” (iPad disconnected) appears and the icon returns to its normal color. If a message is missing or appears twice, or the icon does not change color, send the log file and say how the iPad was disconnected.
- [ ] Clicking “连接其他设备” three times opens the diagnostics panel; three more clicks close it.
- [ ] Library settings (look in the window of the installed Mac app; a browser shows another version): 设置 (Settings) at the bottom of the library sidebar shows the QR code, the address, the connected devices, the permission switches and the storage location; a permission changed there is also changed in the board settings panel, and 所有设置… (All settings) in that panel opens this page. If a section is missing or a change does not stick, send a screenshot.
- [ ] Pointer and motion: moving the pointer over toolbar buttons, title bar buttons, library cards and dialog buttons gives each a gray fill or a slight lift; menus and panels grow from their button and fade out when closed, without flicker or a jump at the start or end. Esc closes the export dialog. If something has no reaction, flickers or jumps, send a screen recording.

- [ ] In iPad Safari in Split View (half screen) or a small Stage Manager window, resize the window and write with the Pencil: the ink appears under the tip. If it is offset, send the Mac log lines starting with `[诊断]` that mention the canvas or resize.

### Library and settings

- [ ] Right-clicking a board shows a menu with “打开” (Open), “重命名” (Rename), “移到文件夹” (Move to folder), “复制” (Duplicate), “导出…” (Export) and “移到回收站” (Move to Trash). Right-clicking the library background shows “新建白板” (New board), “新建文件夹” (New folder), “导入 PDF 或图片…” (Import PDF or image), “以图标显示” (as icons) and “以列表显示” (as list). The menu opens at the pointer, and no system or web view context menu appears. If not, send a screenshot.
- [ ] Library look on the Mac: the back button sits next to the window buttons on their center line and does not touch them; text in the sidebar, the cards and the list is the system font. Check the icon view, the list, the trash and Settings in the light and the dark appearance. If something overlaps or is hard to read, send screenshots of both appearances.
- [ ] Library left open overnight: with the library open at 最近 (Recent), let the Mac sleep past midnight and wake it. Within about 30 s, yesterday's boards move from 今天 (Today) to 本周 (This week). If they do not, send a screenshot and the log file.
- [ ] In the library in the Mac window (not a browser), ⌘N opens the new-board popover with 白板, 笔记 and 导入 PDF 或图片…, ⇧⌘N adds a folder in the sidebar with its name in edit mode, and ⌘I opens the file chooser. If a shortcut does nothing or triggers something else, say which shortcut and what happened.
- [ ] Dragging a board onto a folder in the sidebar moves it into the folder; onto “全部白板” (All boards) moves it out of its folder; onto “回收站” (Trash) moves it to the trash. With two boards selected by ⌘-click, dragging one moves both. If a board cannot be dragged or lands elsewhere, send a screen recording.
- [ ] With the sort set to “手动排列” (Manual), dragging cards in “全部白板” reorders them, and the order is kept after quitting and reopening the app. With the sort set to “修改时间” (Date modified), dragging a card does not change the order.
- [ ] Trash: “恢复” (Restore) on a board in the trash puts it back into its folder. “永久删除” (Delete permanently) on another, after confirmation, removes its `.wbz` from `boards/` in the storage directory. “清空回收站” (Empty trash) asks for confirmation first. If the result differs, send the log file and a screenshot of the trash.
- [ ] Duplicate: “复制” (Duplicate) on an infinite board and on a document board each adds “<name> 副本” right after the original; it opens with the same content, and the document board's copy shows the PDF pages. If the result differs, send a screenshot and the log file.
- [ ] Renaming boards and folders, creating folders, and search work.
- [ ] Back button: clicking 「‹ board name」 at the top of the library's sidebar in the Mac window returns to that board without moving the window; tapping it with a finger on the iPad also returns to the board. If nothing happens or the window is dragged, send a screen recording.
- [ ] In “白板设置” (Board settings) → “存储位置” (Storage), use “更改…” (Change) to switch the storage directory, then switch it back. All boards are present. After switching, the toolbar buttons do not overlap the window buttons, and an image opened with the app from Finder appears as a new board in the new directory. If the result differs, send a screenshot and the log file.
- [ ] An unusable storage directory is explained: in “白板设置” (Board settings) → “存储位置” (Storage), select a folder without write permission, such as `/System`. The window stays on the previous boards, and within a few seconds a message says “无法使用这个目录” (This directory cannot be used) with the selected path and “仍在使用原来的目录” (The previous directory is still in use). If there is no message, send a screenshot and the log file.
- [ ] A failed start is explained: quit the app and run `/Applications/Whiteboard.app/Contents/MacOS/Whiteboard --data-dir /Volumes/no-such-disk/boards` in Terminal. A window titled “白板无法启动” (Whiteboard cannot start) names the storage directory that cannot be opened and what to do; closing it quits the app. If there is no window or text is cut off, send a screenshot and the log file.
- [ ] A storage directory opens only once: with the app running, run `open -n /Applications/Whiteboard.app` in Terminal. After a few seconds the second window says that the boards are open elsewhere; closing it does not affect the first one. If there is no explanation or both accept ink, send a screenshot and the log file.
- [ ] Close and reopen the window. Recently written content is present. The same holds after writing and pressing ⌘Q at once, and after writing, changing the storage directory at once and pressing ⌘Q before the window has changed: the strokes are in the previous directory.
- [ ] A full disk is reported: put the storage directory on a small disk image, fill it with another file and write a few strokes. Within seconds the Mac and the iPad show 无法保存白板. ⌘Q first shows an alert; after 取消 the app is still open. Delete the other file: the message goes away within seconds, ⌘Q quits at once, and the strokes are there after reopening. If there is no message, the app cannot be closed or strokes are missing, send a screenshot and the log file.
- [ ] Each line in the log file `~/Library/Logs/Whiteboard.log` appears only once.

### Feedback

Do these in the app opened with a double-click in Finder: it finds `gh` and the system proxy differently from a run in Terminal. The reports really go to the maintainer's private repository.

- [ ] 帮助 (Help) menu: 提交反馈… opens the dialog, and brings the window back first if it is in the Dock. After 拷贝最近的日志 the window shows 已拷贝最近的日志; pasted into TextEdit, the text starts with the version, the system and a summary of the board, followed by the log of the last 30 minutes. If an item does nothing, send the log lines that start with `app._ask_page`.
- [ ] Submit a report: write a sentence in Chinese; pressing Return to choose a word neither submits nor closes the dialog. Click the screenshot: it shows the window as it was, without the dialog. Click 提交: the dialog closes at once and 正在提交反馈 changes to 已提交反馈. The branch of the private repository has the text, the log and the screenshot, and the pull request has one new comment.
- [ ] Log in for real: run `gh auth logout` in Terminal and submit a report; the message reads 登录 GitHub 后自动提交. Click 登录…, then 拷贝并打开 GitHub, and the dialog changes to 正在等待登录…. Paste the code on the web page and approve. The dialog closes by itself, the message 已登录 GitHub appears, the report is sent, and it leaves 设置 (Settings) → 反馈 (Feedback). If it is not sent, take a screenshot and send the log lines that start with `feedback` and `ghsend`.
- [ ] Turn off Wi-Fi on the Mac and submit a report: the message reads 联网后自动提交. Quit the app, open it again and turn Wi-Fi on: the report is sent within a few minutes, once.

### Open With

CI cannot check these items: they depend on the packaged app's Info.plist and on Finder.

- [ ] In Finder, “打开方式” (Open With) for a PDF, a JPEG and a HEIC file lists the app; the default app for those files is unchanged.
- [ ] With the app closed, opening a PDF with it launches the app and creates a document board; a PDF of several pages opens the import dialog first.
- [ ] With the library showing a folder, opening an image with the app puts the new board in that folder.
- [ ] Double-clicking a `.wbz` from `backups/upgrade/` imports it as a new board, and the file in `backups/` is unchanged.

### Updates (Sparkle)

CI checks that Sparkle loads in the packaged app and that delta updates apply. Installing an update needs a real Mac.

- [ ] Install the newest alpha build from the GitHub Pages site. “关于白板” (About) shows a version ending in `-alpha.<build time>`.
- [ ] Publish another alpha (a merge into `dev` whose message contains `[alpha]`) and wait for CI to pass. Within an hour the update downloads without a prompt; after quitting and reopening the app, “关于白板” (About) shows the new build.
- [ ] 检查更新 (Check for updates) opens the Sparkle window and reports the newest version.
- [ ] Menu bar: the app name reads 白板 and every menu is in Chinese (关于白板, 检查更新…, 服务, 隐藏白板, 隐藏其他, 全部显示, 退出白板; in the Edit menu 剪切, 拷贝, 粘贴, 全选), with no space before the app name. 检查更新… (Check for Updates…) opens the Sparkle window; 关于白板 (About) opens the standard macOS About window in Chinese: the icon, 白板, “版本 1.3.0 (alpha.…)” and the links 更新日志 and 日志文件; 更新日志 opens the releases page in the browser and 日志文件 opens the log in Console. If an item is still in English, the version line lacks the build, or a link does nothing, send a screenshot of the menu or the About window.
- [ ] Upgrading from 1.2.0: the previous update dialog offers this release; after installing it, 检查更新 (Check for updates) opens the Sparkle window.

If an item fails, send the lines of `~/Library/Logs/Whiteboard.log` that start with `Sparkle`, and the output of `/Applications/Whiteboard.app/Contents/MacOS/Whiteboard --check-updater`.

## 2. iPad

Run this section twice: once in the iPad shell and once from the Home Screen icon.

### Shell and toolbar

- [ ] Interface on an old system: on a Mac with an iOS 15 simulator, run `bash tools/ipad_sim/check.sh <a PDF file>`. The last line reports 0 differences (「不一样的 0 处」). Then look at `test-results/ipad-sim/sheet.png`: the two pictures of each screen (old system, current system) look the same. If anything differs, send the output and this picture.
- [ ] Shell: after launch, the “有新版本” (New version available) prompt does not reappear repeatedly. When the shell needs an update, the installed shell has the same version number as the Mac app.
- [ ] Automatic shell update: after the Mac installs an alpha that changes the shell's code (`ipad/`), opening the shell or returning it to the foreground switches straight to TrollStore without a prompt and installs the new shell; after reopening, “版本” on the shell's page in the Settings app shows the new build and the shell no longer switches away. An alpha that only changes the web page does not switch. If it does not switch, switches without installing (the next return shows that the automatic update did not install) or shows “无法打开 TrollStore”, send a screenshot and the lines containing `ipadshell.answer_shell` from the Mac log. Shells from before 2026-12-21 still prompt once; tap “更新”. Manual update: in the shell, the connection icon at the top left opens a panel with an “iPad App” row with the Mac's build; tapping “更新” switches to TrollStore and installs it, and after reopening “版本” in the Settings app shows that build. If it does not switch, send a screenshot.
- [ ] The 2026-11-22 shell: on an iPad that still has the shell from 22 November, open the shell after the Mac updates. It shows “可以更新到 1.3.0.<build>” (1.3.0.<build> is available), and “更新” installs the new shell through TrollStore; after reopening, no prompt appears. If tapping “更新” does nothing, a new shell shows “无法打开 TrollStore” (only new shells show it); if nothing happens at all, send the lines containing `ipadshell.answer_shell` from the Mac log.
- [ ] The toolbar is the tool picker, including on an iPad where the tool picker was previously turned off.

### Library and chrome

- [ ] “白板库” (Library) at the top left opens the library; tapping a board opens it.
- [ ] In the library, tapping a board at a normal pace (not deliberately quick) opens it. The library closes when that board appears, without showing the previous board first. If the tap shows a menu or the previous board appears first, send a screen recording.
- [ ] In the library, long-pressing a board without moving (half a second or more) and then releasing shows its menu (“打开”, “重命名”, “移到文件夹”, “复制”, “导出…”, “移到回收站”). The board does not open, and no magnifier, text selection or system menu appears. Long-pressing and then moving lifts the board, which can be dropped on a folder or “回收站” (Trash) in the sidebar. Long-pressing a folder in the sidebar shows “重命名”, “在此新建白板” (New board here) and “删除文件夹” (Delete folder). If the menu is missing, the board opens, or a system menu appears, send a screen recording.
- [ ] The sidebar button at the top left of the library hides the sidebar, and a second tap shows it. In portrait the sidebar starts hidden and hides again after a row is chosen. If the sidebar covers the content or a button cannot be tapped, send one screenshot in landscape and one in portrait.
- [ ] After tapping a button, menu item or card and lifting the finger, it does not stay highlighted as if still pressed.
- [ ] Gestures: on a document board, hold a page until its menu opens and tap elsewhere to close it, then spread two fingers (zooms in) and drag one finger down (pans, no zoom). If zoom goes the wrong way or a one-finger drag zooms, send a screen recording and say what you did just before.
- [ ] Following the finger: on a large board full of writing, drag back and forth quickly with one finger and pinch in and out; on a document board of a few dozen pages, keep scrolling down. The picture moves with the finger without stutter. While dragging fast the background may show at the edges for a moment and is filled in as soon as the finger stops; ink is never misplaced, broken or blurry. If it still stutters, quickly tap the connection icon at the top left three times to open the diagnostics panel, drag once and send a screenshot (the 画布 line and the 最长 frame).
- [ ] Turning the pages of a real PDF: open a PDF with pictures that is read often (a few dozen pages if possible), in landscape and at full width. Flick down through a dozen pages with one finger, go back two or three pages, flip quickly through a few dozen pages and stop, then jump further with the page scrubber, zoom into a detail and turn a page. The picture follows the finger without stutter. During a fast flip pages may appear blurry at first and turn sharp within about a second after stopping; pages just read are there at once. If it stutters, stays blurry or stays blank, quickly tap the connection status at the top right three times to open the diagnostics panel, turn a few more pages, send a screenshot (the 画布 and 页图 lines and the 最长 frame) and say which step it was.
- [ ] Page scrubber switch: on the iPad, turn off 页码滑条 in the tool picker's “…” menu; scrolling no longer shows the scrubber, and it stays off after reopening the shell; the Mac's scrubber is unaffected. If not, send a screenshot.
- [ ] Page scrubber: on a document board of a few dozen pages, scroll a little; a thin thumb appears on the right and fades after the view stops. Hold the thumb with a finger and drag: the pages move along and the page number shows beside it, and no ink is drawn; releasing stops at the top of that page. Writing with the Pencil right at the screen's right edge still works, and a Pencil landing on the visible thumb writes instead of turning pages. If the thumb cannot be dragged, ink is drawn, or the right edge does not take writing, send a screen recording.
- [ ] On a document board, hold a finger still on a page: after half a second a menu with “在后面插入空白页” (insert a blank page after) appears, without a magnifier, text selection or system menu, and nothing is drawn. Pinching with two fingers does not open it. The tool picker's “…” has “在这一页后面插入空白页”, which adds a page after the one in the middle of the screen. If the menu does not appear or a system menu does, send a screen recording.
- [ ] Connection icon at the top left: blue while connected to the Mac; a tap lists the page the Mac is on, without words such as “已连接” (Connected). After quitting the app on the Mac, the icon turns gray and the Mac's row has “重试” (Retry); it recovers when the app reopens. The shell also has “换一台 Mac…” (Switch Mac). Opening, closing and reopening the panel at a normal pace does not open the diagnostics panel; three quick taps do. If the diagnostics panel opens by accident, say how fast the taps were.
- [ ] Docked at the top in portrait: hold the iPad upright and drag the tool picker to the top edge. It sits 20 points from the edge and covers part of the bar at the top left, with the back arrow still showing. The arrow opens the library; a tap on the covered part only reaches the picker. The bar does not move or fade. Tap “…”: the panel opens downward and fits on the screen. Tap the name at its top: the keyboard opens, a Chinese input method can rename the board, and the name at the top left follows. If not, send a screenshot.
- [ ] Collapsed at the top left: flick the tool picker into the top-left corner, so that the circle covers the back arrow. Tap the circle: the picker opens along the top edge, and the library does not open. Tap the back arrow: the library opens. With the Pencil hovering over the connection icon next to the circle, the circle stays closed; it opens when the Pencil is over the circle. If the library opens by mistake or the arrow cannot be tapped, send a screen recording.
- [ ] iPad mini in landscape, docked on the left: drag the tool picker to the left edge. It is centered vertically and its upper end covers part of the bar at the top left; the back arrow and the connection icon still respond. Tap the connection icon: the panel opens over the picker and every row responds. Tap “…”: the whole panel is on the screen. Without a mini, check another iPad in landscape. If not, send a screenshot and say which iPad it is.
- [ ] New board: tap “新建白板” (New Board) at the top right of the library. The icons of the three rows “白板” (Board), “笔记” (Notes) and “导入 PDF 或图片…” (Import PDF or Image) have a normal size and do not overlap; “笔记” makes a board that extends downwards. No icon in the library, the sidebar or the “…” menu of the tool picker is huge or missing. Otherwise send a screenshot.
- [ ] VoiceOver: turn on VoiceOver in Settings → Accessibility and tap a card in the library. It reads the name, the time and the kind of the board (the card no longer draws an icon for the kind). Otherwise write down what it reads.

### Text input

CI browsers do not reproduce iPadOS problems where a text field does not accept typing. Check these items only on a real device.

- [ ] Library: the search field accepts typing in Chinese and English and filters the results. Long-pressing a board and choosing “重命名” (Rename) lets you type a name. The text fields for creating a folder (“新建文件夹” (New Folder), the last row of the folder list) and renaming one accept typing.
- [ ] While a board rename is in progress on the iPad, rename another board on the Mac. The iPad keyboard stays open and the typed text is kept.
- [ ] iOS does not autocorrect or capitalize the first letter while renaming.
- [ ] Creating a folder in the sidebar: with enough folders that the sidebar scrolls, scroll to the end and tap “新建文件夹” (New Folder), without a hardware keyboard. The name field stays above the on-screen keyboard and does not jump while typing. After Return the keyboard closes, the sidebar stays where it was scrolled to with no blank area below, and the layout and the tool picker position are correct. Do this once in the shell and once in Safari, then rename the lowest folder. If the field is covered, jumps, or a blank area remains, send a screen recording.
- [ ] Split View: with the shell at half and at one third of the screen, look at the library (sidebar open and hidden), “导出” (Export) and “导入 PDF 或图片…” (Import PDF or images…). Text and buttons stay inside the window, do not cover each other, and everything can be scrolled into view. Otherwise send screenshots.
- [ ] Text: the tool picker has 文字 (Text) after the lasso (a blue cap and a T on the barrel), and it rises when tapped. Tap the board with the Pencil: a caret appears. Without a hardware keyboard the on-screen keyboard opens and the text being typed stays above it. If not, send a screen recording.
- [ ] Scribble: first turn on Scribble in the iPad's Settings → Apple Pencil. Open a text box and write “加速度” in it with the Pencil: it turns into typed text, no ink is left on the board and the box stays open. If the writing does not become text, leaves ink or closes the box, send a screen recording.
- [ ] Answer lines (iPad, Scribble on): open a PDF with answer lines, tap the second line with the text tool and write a few words on it with the Pencil. The typed text sits on the line at the size of the question next to it. The Return key moves on to the next line. The Mac shows the same position.
- [ ] Answer lines (iPad): finish, then tap an empty line further down in the same group with the text tool and go on writing with the Pencil. The text appears on the line that was tapped and the earlier text does not move. Then write on several different lines in turn: every time the text goes to the line the Pencil came down on. If words end up on another line, say which line you wrote on and which line they went to.
- [ ] Answer lines (iPad): keep writing past the right end of a line. Nothing is lost; about a second after the Pencil stops, the last word moves to the next line, does not sit on the rule and does not pass its right end. If not, send a screenshot and the PDF.
- [ ] Answer lines (iPad): while editing, swipe left with three fingers to undo and right to redo, then use the undo button above the keyboard. Each step goes back once, the text stays on its lines, and the Mac shows the same.
- [ ] Answer lines (iPad): write one word on each of three lines. Double-tap one of them, choose 选择 (Select) in the menu and type: only that word is replaced. Choose 全选 (Select All) and type: the whole answer is replaced. Undo brings the text back. After Select All, tap elsewhere in the answer and type: nothing that was there is lost. If not, send a screen recording and the iPadOS version.
- [ ] Tap an answer line with the text tool and write with the Pencil at once: the writing goes in. Double-tap text written earlier (a plain text box, and text on an answer line): the caret appears and typing continues it. If not, send a screen recording and the iPadOS version.
- [ ] Existing text: write two or three text boxes on the Mac, then open the iPad shell (or open this board from the library): all the text is there, in the same places as on the Mac. If any is missing, send screenshots of both, say whether the iPad used the shell or Safari, and send the lines from that time in `~/Library/Logs/Whiteboard.log` that contain `hub.open` or 没画出来 (`hub.open` records how many strokes and text boxes that device received; 没画出来 is reported by the iPad itself when it finds a text box it did not draw).
- [ ] Scribble palette (needs the new iPad app): in the iPad app, edit a text box and finish, then write on the board with the Pencil. Scribble's 字 palette does not appear in the bottom-left corner. While editing a text box again, Pencil handwriting inside it still becomes text. If the palette still appears, send a screen recording and the iPadOS version.
- [ ] Tool picker: open the ruler with the iPad in landscape, then turn it to portrait: the ruler can be dragged to the bottom of the screen. Tapping the ruler button raises it and drops it back, both when showing and when hiding. Open the pen size panel and tap the board with a finger: the panel closes and no dot appears. If not, send a screen recording.
- [ ] Deleting text: a selected box has a trash button at the end of its format bar (the strip under the tools on the Mac); it removes the box and ⌘Z brings it back. On the iPad, no trash while typing. Right-click text while holding the pen: the menu reads 编辑文字, 剪切, 拷贝, 复制, 删除 and each works; holding text on the iPad shows the same menu. On the iPad, holding the pen tool, tap a text box with a finger: it is selected with its format bar and trash; tapping empty space deselects it without making a new box, and the Pencil still draws afterwards. If not, send screenshots.
- [ ] Text tool off: on the Mac, turn off 文字工具 (Text tool) in 白板设置 (Board settings) → 这台 Mac (This Mac). The Text button disappears from the toolbar, `T` does nothing, double-clicking existing text does not edit it, and the text is still shown. On the iPad, turn off “…” → 文字工具 in the tool picker: the Text slot disappears and the capsule gets shorter with no gap. Both stay off after reopening. If not, send screenshots.
- [ ] Text sync: while typing on the iPad, the Mac shows “<the iPad's name> 正在编辑” next to that box and cannot edit it; after Esc on the iPad the Mac can. If not, send screenshots of both.

### Embedded pad

Copy `examples/apps/demo/` into `apps/` in the storage directory first.

- [ ] In the iPad shell, open `/apps/demo/`. The diagnostics panel is not available there, but fast Pencil strokes are as smooth as in the whiteboard.
- [ ] The answer field accepts typing, and the tool buttons work.
- [ ] Strokes written in the demo appear on the Mac after opening “示例 第 1 题” under “应用” (Apps) in the library sidebar, with the question image under them.
- [ ] Set “首页” (Home) to `demo` on the Mac. Reopening the shell shows the demo; its “白板” link returns to the whiteboard. Set it back to “白板”.

### Home Screen icon

- [ ] Export (导出): a single PNG, a ZIP of PNG files and a PDF can each be saved (Safari downloads; the shell opens the share sheet). If not, send a screenshot of what appears instead.
- [ ] Export → 调整: a page frame can be dragged and resized by a corner with a finger, and two fingers on the board still pan and zoom. After 清空, dragging on the board with one finger and with the Pencil (also in the shell) each draws a new frame and no ink. If the board pans instead or ink appears, send a screen recording.
- [ ] When importing a document, choosing an image from “照片” (Photos), including HEIC, gives the expected result. Unsupported formats show a message.

### Drawing

- [ ] Highlighter (iPad, Pencil): horizontal lines are wide and vertical ones thin, going back over a place makes it darker, black writing and PDF text under it stay black, and the colour does not change when the pen is lifted. Cover half a page without pausing: it keeps up with the pen. If not, send back a screen recording and the copied log.
- [ ] Apple Pencil: pressure and tilt apply, fast strokes do not break, stroke ends have no blob, and a palm resting on the screen leaves no mark (palm rejection).
- [ ] Continuous writing: fill half a page at normal speed. The ink follows the tip without stutter and no stroke is missing. If it feels slower than 1.3.0, say which board it is, tap the connection icon at the top left three times quickly to open the diagnostics panel, and send a screenshot.
- [ ] One finger pans and two fingers zoom. With finger drawing turned on, one finger draws.
- [ ] Shape recognition (“形状识别” in the tool picker's More menu): draw a slightly curved line with the Pencil and keep the tip still. After about half a second, with the Pencil still down, the line snaps straight on both devices; moving the Pencil then moves the end. One undo brings back the handwriting on both devices. A short hesitation, handwriting that ends with a pause (a letter, a curve), and the switch turned off leave the stroke as written. On failure, send an input recording of the stroke (docs/recording.md) and say whether it snapped too early, too late or not at all.
- [ ] Shape recognition, other shapes: draw ten casual lines, circles and triangles each with the Pencil, ending with a pause. At least nine of each turn into a clean shape, and moving the Pencil before lifting it resizes the shape. If one is missed or wrong, send an input recording.
- [ ] Shape recognition, arrows: draw a line, pause until it snaps straight and lift. Then add two barbs at one end and lift: they become an arrow. One undo brings back the line and the handwritten barbs.
- [ ] Shape recognition leaves writing alone: with the switch on, write half a page of normal notes and circle some words with the highlighter. Then write an L, pausing at the corner before finishing it. Letters and circles stay as written, both parts of the L are there, and one undo removes the whole stroke. If a letter changes, send a screen recording.
- [ ] Pixel eraser: the eraser is narrow with the Pencil upright and wider with the Pencil tilted flat. Tilting the Pencil during one drag changes the width gradually, without lifting.
- [ ] Ruler: tap the ruler button in the tool picker. Two fingers on the ruler move and rotate it while the board stays still, and the angle follows the fingers. Two fingers away from the ruler still pan and zoom the board.
- [ ] Ruler: hold the ruler with one hand and draw along its edge with the Pencil. The line is straight and lies on the edge, also when the board is zoomed in; strokes started a few centimetres away from the ruler are not pulled to it. The Mac shows the line but no ruler.

If a ruler item fails, send a screen recording of the iPad and say whether the page ran in the iPad shell or from the Home Screen icon.

- [ ] Lasso (iPad): tap the lasso between the eraser and the ruler in the tool picker and draw a loop around a few strokes with the Pencil. A solid blue frame with four corner dots appears, each selected stroke is traced in light blue, and a light bar beside the frame offers 剪切, 拷贝, 复制 and 删除 (Cut, Copy, Duplicate, Delete). Drag the tool picker to each edge of the screen in turn: it never covers the bar. Try it once in the iPad shell and once from the Home Screen icon.
- [ ] Lasso (iPad): the Pencil or one finger dragging inside the frame moves the ink while the board stays still; a finger dragging outside the frame pans the board. Two fingers pinching inside the frame scale the ink, not the board. Dragging a corner dot scales it too. After release the Mac shows the same change, and one undo puts it back. Select a few hundred strokes and drag them: they keep up with the hand.
- [ ] Lasso (iPad): tap 拷贝 (Copy), then tap empty paper with the Pencil. 粘贴 (Paste) appears and pastes there. 复制 (Duplicate) adds a copy and selects it. Holding still inside the frame for more than half a second does not open the page menu.
- [ ] Select (Mac): press `V`. Pointing at ink or text shows an outline around it; a click selects it, and it can be dragged straight away. A corner dot scales it, type size included; the left and right sides of a text box rewrap it; Shift-click adds and removes; dragging on empty paper draws a loop. The strip under the tools shows how many items are selected, and its Duplicate and Delete work. Right-clicking something not selected selects it first and shows Cut ⌘X, Copy ⌘C, Duplicate ⌘D and Delete ⌫, and the shortcuts work in the Mac app window (⌘C and ⌘V are not taken by the Edit menu).

If a lasso item fails, send a screen recording and say which device and whether the Pencil, a finger or the mouse was used.
- [ ] Pictures (iPadOS 15.6, in the shell): on a document board, hold the page and choose 插入图片… (Insert Picture…). Take a photo with the camera, then add a picture from Files. Each appears where the page was held, the right way up. Then copy a picture in Photos, hold the page and choose 粘贴 (Paste): the system first shows its own 粘贴 button, and the picture appears once it is tapped, which is expected. If nothing happens, send a screen recording and the iPad log.
- [ ] Pictures: add a photo of tens of megapixels and a very long screenshot. Zoomed in with two fingers, both are sharp, the text in the screenshot is readable, and the page does not reload by itself. Tap a picture to select it, drag it and drag a corner with a finger: it follows the finger. Pinching the page does not stutter. With the picture selected, write on it with the Pencil: ink appears and the picture stays in place.
- [ ] Pictures: zoom in until a picture fills the screen, tap it with a finger to select it, then tap it once more. The selection frame goes away and one finger scrolls again; two quick taps start cropping. Otherwise say how many taps you made and what appeared.
- [ ] Pictures: turn Wi-Fi off, add more than ten photos, then turn Wi-Fi on. The pictures stay visible, and all of them appear on the Mac after it reconnects, without gray boxes. If any is missing, send screenshots from both devices and the log.
- [ ] Picture groups: circle something on a picture with the Pencil, then drag the picture with a finger. The circle moves with it, and one undo takes both back. Otherwise send a screenshot and the log.
- [ ] Locking a picture: select a picture and tap 锁定 (Lock). Dragging a finger on it then scrolls the page, and the Pencil still writes on it. Hold the picture and choose 解锁 (Unlock): it can be dragged again. Say which step fails.
- [ ] Two devices: on the iPad, hold a group and keep dragging it; on the Mac, choose 取消分组 (Ungroup) for that group; then lift the finger. Positions and groups are the same on both. Otherwise send screenshots and logs of both devices.

### Sync

- [ ] With both devices open, strokes drawn on the iPad appear on the Mac immediately, and strokes drawn on the Mac appear on the iPad immediately.
- [ ] Turn off Wi-Fi, draw several strokes, and reconnect. The strokes sync without duplicates.
- [ ] Unsent ink survives closing the page (shell): turn off Wi-Fi on the iPad, draw about ten strokes quickly, and swipe the shell away in the app switcher right after the last one. Open the shell and turn Wi-Fi on: all strokes are there and on the Mac, without duplicates. Repeat in Safari by reloading the page right after writing. If any are missing, say which ones and send the Mac log.
- [ ] On an iPad without permission to manage boards, turn off Wi-Fi, draw several strokes, change boards on the Mac, then turn Wi-Fi on again. The new board does not show the strokes; the previous board has all of them when the Mac opens it. If any are missing, send the lines containing `不收` from the Mac log.
- [ ] Draw one long stroke with the Pencil and change boards on the Mac while the Pencil is still down. The iPad switches after the stroke ends, and the whole stroke is on the previous board. If not, say which board it is on and which part is missing.
- [ ] Edit a text box on both devices: write 买牛奶 on the Mac. Turn off Wi-Fi on the iPad, change the text there to 买牛奶和鸡蛋 at once and move the box a little; on the Mac change it to 买两盒牛奶. After Wi-Fi is on again, both devices show one box with 买两盒牛奶和鸡蛋 at the place chosen on the iPad. Repeat with the editor still open on the iPad and a pinyin word being composed: the text does not move until the word is chosen, and then both edits are there. If not, send screenshots of both devices.
- [ ] Quit and reopen the app on the Mac. The iPad reconnects automatically and no content is lost.
- [ ] The real shell offline, in the simulators on the test Mac: run `bash tools/ipad_offline/check.sh <output folder>`. The last line is `都过了` (all passed). If not, send the output folder.
- [ ] Open the shell without the Mac: quit the app on the Mac, then open the shell from the iPad Home Screen. The last board opens and can be written on; boards never opened on this iPad are dimmed. Without touching the iPad, open the app on the Mac: the ink appears on the Mac after a few seconds. An iPad that has never connected to a Mac shows 找不到 Mac (Mac not found) and 重试 (Retry). If it stays on 正在连接 (Connecting) or the ink does not arrive, send a screenshot and say how long you waited.
- [ ] PDFs without the Mac: with the Mac connected, open a PDF board of ten pages or more, look at the first page only and wait 10 s. Quit the app on the Mac, turn to the last page on the iPad and zoom in: every page has its content and the text is sharp. If a page is blank or blurred, say which one and send the PDF.
- [ ] First update to the shell that carries its own page (1.3.8): before updating, turn off Wi-Fi on the iPad, draw a few strokes, and turn it on again. After TrollStore has updated the shell, the boards and these strokes are there. If any are missing, say which ones and send the Mac log.
- [ ] The Mac falls asleep while a board is open on the iPad. Within about 15 s the iPad shows 找不到 Mac; writing, turning pages and zooming still work. About 10 s after the Mac wakes, the iPad is connected again and the ink appears on the Mac. If the board does not respond, send a screen recording.
- [ ] Cancel switching Macs: quit the app on the Mac, tap the connection icon at the top left in the shell, then 换一台 Mac… (Switch Mac). 取消 (Cancel) is there during the search and on the 找不到 Mac page; it returns to the board, and the ink is still there.
- [ ] In the iPad shell, tap the connection icon at the top left: the first row is this Mac. Turn to another page and zoom on the Mac, then tap 前往 (Go): the iPad shows the same area as the Mac window. Clicking the iPad's 前往 in the Mac's 连接其他设备 panel does the same the other way, and so does clicking it in the library's 设置 (Settings) page, which closes the library. Open the board in a browser on another computer and leave it alone: its row on the Mac has 前往. If it shows 没有打开白板, send the lines containing `hub._on_view` from the Mac log. If they differ, send screenshots of both screens and the Mac's log file.

### Feedback

- [ ] … in the tool picker → 提交反馈…: with the on-screen keyboard open, the text field and 提交 stay on screen, and the two rows can be scrolled to. After submitting, the iPad shows 已提交反馈.
- [ ] … in the tool picker → 拷贝最近的日志, once in the shell and once in Safari: 已拷贝最近的日志 appears, and the Mac's log can be pasted into Notes. If 无法拷贝日志 appears, say whether it was the shell or Safari, and the system version.
- [ ] Turn off Wi-Fi on the iPad: 拷贝最近的日志 is dimmed. Write a few strokes and submit a report; the message reads 连上 Mac 后自动提交. Close the app from the app switcher, open it again and turn Wi-Fi on: the strokes and the report arrive, each once.

## 3. Read-only board (optional)

This section verifies the read-only notice itself.

- [ ] Copy a board's `.wbz` file as a backup. Then change a few bytes of the original file in a text editor.
- [ ] Open the board. Both devices show the read-only notice, and drawing pans the canvas instead.
- [ ] On the Mac, choose “仍然编辑” (Edit anyway). A copy of the original file appears in `backups/locked/`, and both devices can continue drawing.
- [ ] Restore the file from the backup.

## 4. Publish the release

When every item passes and CI is green on the latest `dev` commit, fast-forward `stable` to `dev`. This push publishes the release:

```bash
git fetch origin && git push origin origin/dev:refs/heads/stable
```

`.github/workflows/release-tag.yml` checks the version, the changelog and the CI result, tags the commit with the version in `whiteboard/__init__.py`, and starts CI on the tag. If a check fails, nothing is tagged or published, and the run log gives the reason. For a prerelease, push the tag yourself (for example `v1.0.0-rc.1`).

| Tag | Published as | Offered by the in-app updater |
| --- | --- | --- |
| `v1.0.0` | Release | Yes: Sparkle `stable` channel, and the previous updater through `releases/latest` |
| `v1.0.0-rc.1` (contains a hyphen) | Prerelease | Only to Macs on the `alpha` channel |

- CI (`.github/workflows/ci.yml`) runs every job, publishes the Sparkle update to GitHub Pages, then publishes the `.zip` and the `.ipa` to the GitHub Release.
- Builds with Sparkle read `appcast.xml` on GitHub Pages. Builds without it (1.2.0 and earlier) read `releases/latest`, which excludes prereleases.
- The release notes are the section of `CHANGELOG.md` for that version (`packaging/release_notes.py`). The update dialog shows these notes. A prerelease without its own section uses the section of the corresponding release version. If no section exists, GitHub generates the notes.
