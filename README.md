# Whiteboard

A shared handwriting whiteboard for a Mac and an iPad on the same local network.

English | [简体中文](README.zh-CN.md)

## Overview

Whiteboard is a Mac app that serves a handwriting board to the local network. The Mac and an iPad open the same board, and every stroke appears on the other device in real time. All traffic stays on the LAN. There is no account and no cloud service; the only outbound connections are the update checks against the project's GitHub Pages site and GitHub Releases.

```
┌──────────── Mac ────────────┐            ┌─────── iPad ───────┐
│ pywebview window (role=mac) │            │ Home screen icon   │
│   library / background      │  WebSocket │   Full-screen page │
│   zoom / export PDF, PNG    │◀──────────▶│   Apple Pencil     │
│ aiohttp server + mDNS       │    LAN     │                    │
│ boards stored as vectors    │            │ IndexedDB cache    │
└─────────────────────────────┘            └────────────────────┘
```

## Features

- **Real-time sync over the LAN.** The Mac serves the page and stores the boards; any device on the network opens the page in a browser and writes.
- **Vector ink.** Strokes are stored as points, not images. A 500-point stroke is usually under 2 KB. Outlines are drawn with [perfect-freehand](https://github.com/steveruizok/perfect-freehand).
- **Apple Pencil input.** Pressure and tilt set the pen width, the palm is ignored while the Pencil is down, and fingers pan and zoom unless finger drawing is on.
- **Ruler on the iPad.** Turn it on in the tool picker, move and rotate it with two fingers, and draw straight lines along its edge with the Pencil. The ruler stays on the iPad; the lines sync.
- **Shape recognition.** With it turned on, a stroke whose pen stays still for half a second at the end becomes a clean straight line, arrow, circle, ellipse, rectangle, triangle or quadrilateral. Moving the pen before it lifts drags the end of a line or arrow and resizes the other shapes. A V, two barbs or a small triangle added to the end of a straightened line turns it into an arrow without a pause. Strokes that match no shape clearly, such as wavy lines and letters, stay as drawn, and one undo brings back the handwriting. It is off by default and turned on per device next to finger drawing.
- **Two erasers.** The object eraser deletes the stroke it touches; the pixel eraser removes only the swept area and keeps the ink as vectors.
- **Select and lasso.** On touch devices the lasso selects ink and text with a loop; on the Mac the tool is called 选择 (Select) and a click also selects. A selection can be dragged, scaled by its corners, cut, copied, deleted, duplicated and pasted. Every device follows, and each action is undone in one step.
- **Text.** Click to type, or drag diagonally for a box of fixed width; size, bold and color are changed in the options strip under the tools on the Mac, and in the format bar above the box on touch devices. Every device follows, and exported PDFs contain text that can be selected and searched. See [Text](#text).
- **Pictures.** Paste a screenshot or a photo onto a page or drop it there, resize, crop and turn it, and write on it. See [Pictures](#pictures).
- **Three board kinds**, including document boards for annotating a PDF or an image and exporting it with the ink; pages are chosen at import, and blank pages can be inserted later.
- **Export.** Pick pages by thumbnail in a dialog and export PDF, PNG, or a WBZ file that the app can open again; ordinary boards are paginated automatically, and the page frames can be adjusted by hand. See [Export](#export).
- **Library.** Folders, search, sorting, duplicating and a trash; right-click menus, multiple selection and shortcuts on the Mac, long-press menus on the iPad.
- **Updates in the app.** From 1.3.0 on, the Mac app checks for, downloads and installs updates through Sparkle. See [Updates](#updates).
- **Offline writing.** Strokes queue locally and in IndexedDB and are sent in order when the connection returns.
- **Pairing with an iPad.** After scanning a code, the iPad app keeps every board. Without the Mac they can be opened, written on and created, and both sides are merged when they meet again. See [Pairing with an iPad](#pairing-with-an-ipad).
- **Feedback.** Write a sentence in the app and submit it with a screenshot and the recent log attached, or copy the log on its own. See [Submitting feedback and copying the log](#submitting-feedback-and-copying-the-log).
- **Permissions.** Any device on the network can write. Managing boards, changing settings, clearing and exporting are each granted separately on the Mac.
- **Sketch.** Write freely on the iPad, then copy a PNG from the sketch that pops up from the Edge toolbar on the Mac into Claude or other pages; it is discarded when closed and never stored. See [docs/sketch.md](docs/sketch.md).

## Requirements

| Item | Requirement |
| --- | --- |
| Server | A Mac with macOS 11 or later. Releases are published for Apple silicon (`arm64`) only; for Intel, see [Building](#building). |
| iPad | Safari. Apple Pencil is optional; the input handling is tuned for it. |
| Network | Both devices on the same network; the router must not block mDNS/Bonjour. |
| Running from source | Python 3.10 or later (releases are built with 3.12). |

## Installation

### Download

1. Download `Whiteboard-<version>-macos-arm64.zip` from the repository's Releases page.
2. Unpack it and drag **Whiteboard.app** into `/Applications`.

The first launch shows two system prompts. Each appears once.

| Prompt | Action |
| --- | --- |
| "Cannot verify developer" | The app is ad-hoc signed. Right-click the app, choose **Open**, then **Open** again. Afterwards, double-clicking works. |
| "Whiteboard would like to find and connect to devices on your local network" | Allow it. Otherwise the iPad cannot reach the Mac. This prompt exists since macOS 15. |

### Updates

Builds published from 1.3.0 on update through [Sparkle](https://sparkle-project.org). The app reads `appcast.xml` from the project's GitHub Pages site, downloads only the changed parts of the app when it updates from one of the three previous builds, and checks the EdDSA signature of every download. Sparkle's own window shows the new version and its release notes; 检查更新… (Check for Updates…) in the app menu opens it.

| Channel | Published | Checked |
| --- | --- | --- |
| `stable` | for each update of the `stable` branch (CI adds the `v*` tag) | once a day |
| `alpha` | for a merge into `dev` whose message contains `[alpha]`, after all CI jobs pass, and for prerelease tags such as `v1.3.0-rc.1` | every hour; downloaded automatically and installed when the app quits |

- A build remembers its channel in the configuration file (`update_channel`) on first launch, so an alpha install stays on alpha after a stable release. Set `update_channel` to `stable` to leave the alpha channel.
- The first install of a build comes from the Pages site (its index page links the newest build of each channel) or from the Release.
- How the feed, the delta updates and the signing work: [docs/design/ci-and-updates.zh-CN.md](docs/design/ci-and-updates.zh-CN.md) (Chinese).

1.2.0 and earlier have their own updater: it reads `releases/latest` on GitHub and offers 1.3.0 in its update dialog. From 1.3.0 on, the app has no updater other than Sparkle. A build without Sparkle (running from source, or a local build without the public key) does not update itself; update it with `git pull` or install a new download.

In the Mac window, the app menu (白板) holds 关于白板 (About) and 检查更新… (Check for Updates…), the 帮助 (Help) menu holds 提交反馈… (Submit Feedback…) and 拷贝最近的日志 (Copy Recent Log), and the whole menu bar is in Chinese. 检查更新… opens the Sparkle window directly; when running from source it says to update with `git pull`, and in a packaged build without a working Sparkle it reads 这个版本不支持自动更新 (this version does not support automatic updates), with the reason in the log file. 关于白板 opens the standard macOS About window: the app icon, name and version (an alpha shows its build time in parentheses, for example 版本 1.3.0 (alpha.20261121.150435); a source run shows `branch@commit`), and below them two links: 更新日志 (changelog) and 日志文件 (log file, opens in Console). The address for the iPad is under 连接其他设备 (Connect other devices).

### Running from source

```bash
git clone https://github.com/Maimai-l/white-board.git
cd white-board
```

| Script | Effect |
| --- | --- |
| `start-whiteboard.command` | First run creates the environment and installs the dependencies; later runs open the window directly. |
| `browser-mode.command` | Runs `start-whiteboard.command --headless`: serves only, for access from a browser. |
| `update.command` | Runs `git pull --ff-only`; changed dependencies are installed on the next start. |

> **Note**
> If macOS refuses to open a script ("unidentified developer"), right-click it, choose **Open**, then **Open** again, or run `xattr -dr com.apple.quarantine <repository folder>` once.

To run it by hand:

```bash
pip install -r requirements.txt
python run.py                 # opens the Mac window and serves on the LAN
```

| Option | Effect |
| --- | --- |
| `--headless` | Serve only, without a window. |
| `--port 9000` | Listen on another port (default 8848). A taken port rolls over to the next one, up to 20 attempts. |
| `--data-dir DIR` | Store boards in another directory. |
| `--mdns` | Also register an `_http._tcp` service. On macOS this is left to the system by default. |
| `--no-mdns` | Do not register the `_http._tcp` service. |
| `--no-bonjour` | Do not register the `_whiteboard._tcp` service that the iPad shell uses. |
| `--debug` | Enable debug logging and the developer tools. |
| `--version` | Print the version. |

> **Note**
> `--port` and `--data-dir` apply to one run only and are not written to the configuration. To change the storage directory permanently, choose it in board settings. A port that rolls over because it is taken is also used for that run only; the next launch tries the configured port again.

连接其他设备 (Connect other devices) on the right of the title bar shows the address for the iPad, in the form `http://your-mac-name.local:8848/`, and its QR code.

### Building

Updating the `stable` branch tags the version in `whiteboard/__init__.py`, then builds and publishes a Release, including the iPad shell IPA of the same version:

```bash
git push origin origin/dev:refs/heads/stable
```

The `CI` workflow can also run manually from the Actions page with `jobs` set to `package`; it produces build artifacts without publishing a Release. To build locally:

```bash
pip install pyinstaller
python packaging/make_icns.py packaging/whiteboard.icns
WHITEBOARD_VERSION=1.1.0 pyinstaller --noconfirm packaging/whiteboard.spec
```

- A local build includes the iPad shell only if `packaging/ipad/Whiteboard.ipa` exists; otherwise the install page points to the Release download.
- A local build has no Sparkle unless you run `packaging/fetch_sparkle.sh` and `packaging/embed_sparkle.sh dist/Whiteboard.app`, then `packaging/sign_app.sh dist/Whiteboard.app`; without `SPARKLE_FEED_URL` and `SPARKLE_PUBLIC_ED_KEY` it does not update itself.
- An Intel build needs a local build on an Intel Mac, or a `macos-13` / `x86_64` runner for the `package` job in `.github/workflows/ci.yml`.
- Before turning a prerelease into a release, follow [docs/release-checklist.md](docs/release-checklist.md).

The packaged app and source runs share `~/Library/Application Support/Whiteboard`, so switching between them keeps the boards. The packaged app writes its log to `~/Library/Logs/Whiteboard.log`.

## Connecting an iPad

In the Mac window, click 连接其他设备 (Connect other devices) on the right of the title bar. A panel opens under the button:

| Part | Content |
| --- | --- |
| QR code and pairing code | Scan the code with the Whiteboard app on the iPad, or type the digits there, to [pair](#pairing-with-an-ipad). The iPad's own Camera app opens the board in Safari instead. The code changes each time the panel opens, after 5 minutes and after it was used. |
| Address | For example `your-mac-name.local:8848`; 拷贝 (Copy) next to it copies the full address. |
| 在 iPad 上安装白板 (Install on iPad) | Switches the QR code to the install page of the [iPad shell](#ipad-shell); a second click switches back. |

While devices are connected, the panel lists them first (see [Going to where another device is looking](#going-to-where-another-device-is-looking)), and 添加设备 (Add device) shows the parts above.

- While another device is connected, the 连接其他设备 icon is blue. When a device connects or disconnects, a message such as 「iPad 已连接」 (iPad connected) or 「iPad 已断开」 (iPad disconnected) appears in the window.
- 连接其他设备 appears only in the Mac window. Clicking outside, pressing Esc, or clicking the button again closes the panel.
- Clicking 连接其他设备 three times opens the diagnostics panel; see [Diagnostics panel](#diagnostics-panel).

### Going to where another device is looking

The 连接其他设备 panel in the Mac window and the panel under the connection icon at the top left on the iPad list the other devices that have this board open:

- Name: the Mac window is 「Mac」, an iPad is 「iPad」, and a browser is named by its system and browser, for example 「Windows 上的 Edge」 (Edge on Windows). From the second device with the same name on, a number is added, for example 「iPad 2」.
- Under the name: on a document board, the page that device is looking at; 正在查看 <board name> (looking at another board) when it shows another board; 没有打开白板 (no board open) while its library is open, with no 前往.
- 前往 (Go): jumps to the area that device sees. The whole area fits on your screen, centered; when the two screens have different proportions, the extra space is at the sides or at the top and bottom. If that device shows another board, that board opens first; clicked in the library's 设置 (Settings), it closes the library and then jumps.

Where each device is looking is kept only in the Mac's memory, never in the board file.

**同步切换白板 (Switch boards together).** A switch in the same panel, on the Mac and on iPads with the Manage boards permission. It is on by default: when one device changes boards, the others follow. When it is off, the iPad and the Mac window each keep their own board, and a new or imported board opens only on the device that made it; devices without the Manage boards permission still follow the Mac window. Turning it on again brings the other devices to the board of the device where it was turned on.

### Pairing with an iPad

A paired iPad keeps every board and stays the same as the Mac by itself. Without the Mac, any board can be opened, written on, created, renamed or deleted on the iPad, and PDFs and pictures can be imported; the two are merged when they are connected again. This needs the [iPad shell](#ipad-shell).

1. On the iPad, tap the connection icon at the top left, then 配对 (Pair) with the Mac's name. The iPad opens the camera and the Mac window shows a QR code by itself; if it does not, click 连接其他设备 in the Mac window.
2. Point the iPad at the code. Without a camera, type the 6 digits next to it.
3. The boards appear in the iPad's library, and the sidebar counts them: 正在同步 32 / 240 (Syncing).

- **Both sides changed the same board.** All strokes are kept. When both sides changed the same text box, what was typed on either side is kept.
- **PDFs.** All of them are downloaded by default, until the iPad has less than 500 MB free. A board that is not downloaded has a cloud mark and opens once the Mac is connected. 自动下载 PDF (Download PDFs automatically) in the library's 设置 (Settings) turns this off.
- **Permissions.** A paired iPad can do what the Mac window can. 浏览器访问权限 (Browser access) does not apply to it.
- **Removing.** On the Mac or the iPad, open 设置 (Settings) in the library, click ⋯ next to the device under 已配对设备 (Paired devices) and choose 移除… (Remove). Syncing stops, and both sides keep their boards.
- An iPad pairs with one Mac; a Mac can pair with several iPads. The iPad can also export while the Mac is away; a PDF that is not downloaded yet needs the Mac first.

### Home screen profile

1. In the Mac window, open 设置 (Settings) in the library and click 存储描述文件 (Save profile) under 已配对设备 (Paired devices) to save `whiteboard.mobileconfig`. Safari on the iPad can also open `http://your-mac-name.local:8848/profile.mobileconfig` directly.
2. On the iPad, open the profile, then **Settings** → **Profile Downloaded** → **Install**. The profile is unsigned; confirm the installation.
3. A **Whiteboard** icon appears on the home screen. It opens the board full screen, without Safari's address bar.

The profile uses the `.local` mDNS host name, so it keeps working when the Mac's IP address changes. macOS publishes that name through its own Bonjour responder; `--mdns` only adds an `_http._tcp` service for discovery tools, and a failure there does not affect use.

### iPad shell

The iPad shell is an optional native app that wraps a `WKWebView`. It carries the same page and passes UIKit Pencil samples to it. Without the Mac it still opens the last board and any other board opened on this iPad, and sends what was written when the Mac is back; a board that was never opened needs the Mac, unless the iPad is [paired](#pairing-with-an-ipad). The page is updated with the shell, which updates itself after the Mac is updated.

| Input path | New Pencil positions per second | Coordinates | Predicted samples |
| --- | --- | --- | --- |
| Safari | about 60 | integers | no |
| iPad shell | about 240 | fractional | yes |

The shell installs through TrollStore, so the iPad must run a version TrollStore supports: iPadOS 14.0 beta 2 through 16.6.1, 16.7 RC, or 17.0. Without TrollStore, use the home screen profile; the features are the same.

1. In the 连接其他设备 panel in the Mac window, click 在 iPad 上安装白板 (Install on iPad), after 添加设备 (Add device) if devices are connected. The QR code changes to the install page, `http://your-mac-name.local:8848/ipad`. Scan it with the iPad camera, or open the address in Safari on the iPad.
2. In TrollStore's settings, enable URL schemes. Then tap **安装白板外壳** (Install shell).
3. Open the shell. With one Mac on the network, it connects directly; with several, it lists them. If the router blocks Bonjour, return to the install page and tap **打开外壳** (Open shell).

- **Updates.** After the Mac is updated, if it carries a newer shell, the shell passes the package to TrollStore by itself the next time it is opened. It shows a prompt only if the last automatic update did not install; you can also tap 更新 (Update) in the library's 设置 (Settings), or in the panel under the connection icon while the iPad is not paired.
- **Another Mac.** Remove the paired Mac first, if there is one. Then use 换一台 Mac… (Switch Mac) in the panel under the connection icon at the top left, or turn on 重新查找 Mac (Find Mac again) under Whiteboard in the iPadOS Settings app. Either way the shell lists what it finds, even a single Mac, so you can confirm the choice.
- **Discovery.** The Mac registers `_whiteboard._tcp` through the system mDNS responder. `--no-bonjour` turns this off; the install page is then the only way in.
- **Exports.** The shell receives exported files as downloads and opens the system share sheet, so they can be saved to Files or sent.

Design and acceptance criteria: [docs/ipad-shell.md](docs/ipad-shell.md).

## Usage

### Window

The interface follows the system controls and the system blue accent. The chrome differs by device. Each entry appears only if the device has the matching permission: 白板库 (Library) needs Manage boards, 导出 (Export) needs Export board, and 白板设置 (Board settings), like 背景 (Background) on touch devices, needs Board settings (白板设置 always appears in the Mac window).

**Mac window and desktop browsers**

- **Top bar:** a solid bar along the top. On the left, 白板库 (Library) and the board name, with the folder's name under it when the board is in a folder; in the middle, the tools (select, pen, marker, highlighter, eraser, text) with 撤销 (Undo) and 重做 (Redo) next to them; on the right, zoom (缩小 (zoom out), the current percentage, 放大 (zoom in)), 连接其他设备 (Connect other devices; only in the Mac window, see [Connecting an iPad](#connecting-an-ipad); blue with the device name next to it while a device is connected, or “N 台设备” for several), 导出 (Export) and 白板设置 (Board settings). In the Mac window this bar is the window's title bar: the close, minimize and zoom buttons sit at its left end, dragging an empty part of it moves the window, and double-clicking an empty part zooms the window (or minimizes it, following the setting in System Settings → Desktop & Dock). The library's top bar works the same way. While a dialog (import, export, confirmation) is open, dragging the dimmed area behind it also moves the window; as with Mac sheets, clicking the dimmed area does not close the dialog, its buttons or Esc do.
- **Options strip (under the tools):** with the pen, marker or highlighter chosen, 8 colors and 5 widths; each pen keeps its own, and its tip in the top bar shows its color. With the eraser chosen, the object and pixel erasers. With text chosen, the size, bold and text colors. With the select tool, the actions for what is selected; it is hidden while nothing is selected.
- **Tooltips:** resting the pointer on a button in the top bar shows its name and shortcut under it.
- **Zoom:** clicking the percentage (for example `100%`) opens a menu: zoom in, zoom out, actual size and 回到内容 (back to content). In a window narrower than 940 points only the percentage stays, and the devices button shows only its icon.
- **Board settings:** the background, the 文字工具 (Text tool) switch under 这台 Mac (This Mac; 这台设备 in a desktop browser) and on document boards the 页码滑条 (page scrubber) switch, the permissions of other devices, the storage location, and 清空白板… (Clear board…) at the bottom.
- **Connection status:** in a desktop browser, a red dot appears next to the board name while the connection to the Mac is lost, yellow while connecting, and nothing while connected. The Mac window has no dot.

**iPad and other touch devices**

- **Top left:** the back button 白板库 (Library), the board name and the connection icon, in one bar. Without the Manage boards permission there is no back button. The icon is blue while connected to the Mac and gray otherwise; tapping it lists the page the Mac and the other devices are on, with 前往 (Go) to jump there, see [Going to where another device is looking](#going-to-where-another-device-is-looking). While not connected, the Mac's row has 重试 (Retry). In the iPad shell, the panel also has 配对 (Pair), 换一台 Mac… (Switch Mac) and the shell's update while it is not paired; once paired, it shows the time of the last sync while the Mac is away. Three quick taps open the diagnostics panel. There are no buttons at the top right.
- **Toolbar:** the tool picker on the iPad, the classic toolbar on other touch devices. Touch devices have no zoom control; pinch to zoom.
- The tool picker floats above everything else and docks to any edge or corner, 20 points from the edge of the screen. Where it covers the bar at the top left, taps go to the picker. The bar never moves or changes size because of the picker.
- While a picker panel (size, color or “⋯”) is open, a finger tap on the board only closes the panel, without drawing or panning; the Pencil still writes.

### Toolbars

The iPad uses the **tool picker**; every other device uses the **classic toolbar**. A device counts as an iPad when its User-Agent contains `iPad`, when it reports `Macintosh` with more than one touch point (iPadOS Safari uses a desktop User-Agent), or when the page runs inside the iPad shell. There is no switch between the two.

| | Tool picker (iPad) | Classic toolbar (other devices) |
| --- | --- | --- |
| Tools | Pen, marker, highlighter, eraser, lasso, text; each pen keeps its own color and width | Pen, marker, highlighter, eraser, lasso (选择 (Select) on the Mac and in desktop browsers), text; on the Mac and in desktop browsers each pen keeps its own color and width |
| Color and width | Tap the tool in use for the width panel; tap the rainbow swatch for the color picker | Mac and desktop browsers: the options strip under the tools, with 8 colors and 5 widths, or the object and pixel erasers when the eraser is chosen. Touch devices: the 颜色与粗细 (Color and width) button opens the same choices |
| Other controls | Undo, redo, ruler; “⋯” is 更多 (More), listed below | Mac and desktop browsers: 撤销 (Undo), 重做 (Redo) and zoom in the top bar; switches and clearing are in 白板设置 (Board settings). Touch devices: 撤销 (Undo), 重做 (Redo) and 更多 (More) in the toolbar |
| Position | Docks to any of the four edges, or shrinks to a circle in a corner | Mac and desktop browsers: the middle of the top bar. Touch devices: bottom center |
| Shortcuts | — | Mac and desktop browsers: `V` select (`L` also works), `P` pen, `M` marker, `H` highlighter, `E` eraser, `T` text, without ⌘ |

更多 (More) on touch devices (“⋯” in the tool picker on the iPad). Items the device has no permission for do not appear:

| Item | Detail |
| --- | --- |
| The board name | Tap it to rename the board in place; needs the Manage boards permission. |
| 导出… (Export) | Opens the export dialog; needs the Export board permission. |
| 在这一页后面插入空白页 (Insert a blank page after this page) | Only on document boards; needs the Manage boards permission. See [Documents (PDF and images)](#documents-pdf-and-images). |
| 回到内容 (Back to content) | Moves the view back to the ink, like 回到内容 in the zoom menu on the Mac. Only on devices without the tool picker. |
| 背景 (Background) | Blank, grid, lines or dots; needs the Board settings permission. On document boards it is called 空白页的背景 (background of blank pages). |
| 用手指绘图 (Draw with finger), 形状识别 (Shape recognition) | Switches. |
| 文字工具 (Text tool) | Switch; when off, the toolbar has no Text button. See [Text](#text). |
| 页码滑条 (Page scrubber) | Switch, only on document boards. |
| 自动最小化 (Auto-minimize) | Switch, only with the tool picker: the picker shrinks to a circle when a stroke starts. |
| 提交反馈… (Submit feedback), 拷贝最近的日志 (Copy recent log) | See [Submitting feedback and copying the log](#submitting-feedback-and-copying-the-log). The log cannot be copied while the Mac is not connected. |
| 清空白板… (Clear board) | Clears the whole board after confirmation; needs the Clear board permission. |

The tool picker is the implementation in [static/vendor](whiteboard/web/static/vendor/README.md), with these additions:

- Tapping the tool in use opens the width panel. The rainbow swatch opens the full color picker (swatches, spectrum, sliders).
- Dragging the grip docks the picker to any of the four edges; the top edge uses the bottom layout with panels opening downward. An edge becomes the target after a dwell of 250 ms inside its zone. A flick continues by inertia past the release point; animations can be interrupted at any point. The constants are in `TUNING` at the top of `static/js/pkpicker.js`.
- Dropped in a corner, the picker shrinks to a circle showing the current tool and expands when the Pencil or the cursor is over it. A finger has no hover and taps the circle.
- Undo and redo use the board's own history; the buttons follow its state.
- The picker is hidden while the library is open.
- A 文字 (Text) slot follows the lasso. Its art is drawn like the vendor tools (a blue cap and a T on the barrel), and the picker is one slot longer.
- The vendor canvas, ruler and lasso selection are not used. The vendor's lasso and ruler buttons are kept: the lasso selects the board's ink (see [Lasso](#lasso)), and the ruler button turns on the board's own ruler, which has the same look as the vendor ruler (see [Ruler](#ruler)). Opacity is not available because the stroke format has no field for it.

Background blur is turned off while a stroke is in progress. The tool picker is never frosted, because it sits over the writing area.

### Pencil, finger and palm

| Input | Behavior |
| --- | --- |
| Apple Pencil | Draws. By default only the Pencil draws. |
| Finger (default) | One or two fingers pan and zoom. |
| Finger (finger drawing on) | One finger draws; two fingers pan and zoom. A stroke just started is withdrawn when a second finger lands. The setting is remembered on the device. |
| Palm | Ignored while the Pencil is down and for 0.5 s after it lifts. Movement from a palm that landed before the Pencil is undone when the Pencil lands. |

- The pen varies its width with pressure and tilt. The marker has a uniform width. The highlighter has a flat, upright nib: horizontal lines are wide and vertical ones thin, going over the same place again is darker, and the writing under it is not faded.
- The pressure curve fits the range an iPad reports: a whole line of handwriting falls between 0 and 0.13. See [docs/format.md](docs/format.md).
- The page suppresses Safari's text selection, lookup and long-press gestures on the canvas, which otherwise take over fast strokes.
- Text fields (board names, search, folder names) accept typing normally.

### Ruler

The ruler button in the tool picker shows or hides a ruler on the iPad, like the ruler in the iPad's own apps. The button is a toggle: each tap raises it and drops it back, both when showing and when hiding the ruler, rather than staying raised like a pen. After the iPad turns, the ruler can still be dragged anywhere on the screen. The ruler exists only on that iPad: it is neither synced nor shown on the Mac, and it is hidden again when the page reloads. Lines drawn along it sync like any other stroke.

| Input | Behavior |
| --- | --- |
| One finger on the ruler | Moves the ruler. |
| Two fingers on the ruler | Move and rotate the ruler. While the ruler turns, the angle to the horizontal (0° to 90°) is shown on it and fades out shortly after it stops; the angle snaps to multiples of 45° within 2°. |
| Fingers that start off the ruler | Pan and zoom the board as usual. If the first finger is on the ruler and the second lands off it, both pan and zoom the board. |
| Pencil starting on the ruler or within 24 pt of an edge | Draws along that edge: every point of the stroke lies on the edge line. The distance is measured on the screen, so it does not change with the zoom. |
| Pencil starting farther away | Draws as usual. |

The ruler stays in place on the screen when the board is panned or zoomed, and it holds still while a stroke along it is in progress. With finger drawing on, a finger stroke near an edge snaps the same way.

### Select (Mac)

On the Mac and in desktop browsers the lasso is called 选择 (Select). It is the first tool in the top bar, and `V` (or `L`) also chooses it. Pointing at ink or text shows an outline around it: that is what a click selects.

| Action | Result |
| --- | --- |
| Click ink or text | Selects it. A blue frame with a dot at every corner goes round it, and every selected stroke is traced in light blue: writing inside the frame without the tracing is not selected. |
| Drag | Moves it. Something not yet selected can be dragged straight away. |
| Drag a corner dot | Scales in proportion from the opposite corner, line width and type size included. |
| Drag the left or right side of a text box | Changes the width of the box. The type size stays the same and the text rewraps. |
| `Shift`-click | Adds to the selection, or takes away what is already selected. A loop drawn with `Shift` held adds to the selection. |
| Drag on empty paper | Draws a loop, with the same rule as the lasso. |
| Double-click text, or press return with it selected | Edits it. |
| Click empty paper, or press Esc | Clears the selection. |

While something is selected, the options strip under the tools shows how many items are selected, with 复制 (Duplicate) `⌘D` and 删除 (Delete) `⌫`; for a single text box it shows the size, bold, color and delete controls of the text. A right-click selects what is under the pointer before the menu opens. The clipboard, syncing and undo work as for the lasso, in the next section.

### Lasso

On touch devices the lasso is after the eraser in the classic toolbar, and between the eraser and the ruler in the tool picker. With the lasso chosen, draw a loop around ink: a stroke with more than half of its points inside the loop is selected. A blue frame with a dot at each corner goes round the selected ink, and every selected stroke is traced in light blue: writing inside the frame without the tracing is not selected.

| Input | Behavior |
| --- | --- |
| Pencil outside the selection | Draws a loop. A tap on empty paper clears the selection. |
| Pencil or finger dragging inside the selection | Moves the selected ink. |
| Dragging a corner dot | Scales the ink in proportion from the opposite corner, line width included. |
| Two fingers pinching inside the selection (touch devices) | Scales and moves the selected ink. |
| Finger outside the selection | Pans and zooms the canvas as usual. With finger drawing on, a finger draws a loop too. |

On touch devices a bar offers 剪切 (Cut), 拷贝 (Copy), 复制 (Duplicate) and 删除 (Delete). It is under the frame, above it when there is no room below, and inside it when there is no room on either side; it is hidden while the ink is dragged. After copying, a Pencil tap on empty paper shows 粘贴 (Paste), which pastes at that spot. On the Mac, right-clicking the selection opens the same items (Cut ⌘X, Copy ⌘C, Duplicate ⌘D, Delete ⌫); after copying, ⌘V pastes at the pointer, or right-click empty paper and choose 粘贴 (Paste).

- A duplicate is placed a little to the lower right and becomes the selection.
- Copied ink is kept only in the page: it can be pasted on another board, is cleared when the page reloads, and cannot be pasted on another device.
- While moving or scaling, only this device's view changes; the result syncs to every device on release. Each move, scale, duplicate, paste and delete is undone in one step.
- Choosing another tool or switching boards clears the selection.

### Text

Text follows the lasso in the toolbar and the tool picker of touch devices. On the Mac it is the last tool in the top bar, and `T` also chooses it.

To work without text, turn off 文字工具 (Text tool) in the board settings on the Mac, or in 更多 (More) on touch devices. The toolbar then has no Text button, `T` does nothing, and text cannot be edited. Existing text is still shown, synced and exported, and the select tool and the lasso can still select, move and delete it. The setting applies to this device only and is remembered.

| Action | Result |
| --- | --- |
| Click or tap | A caret appears there; type straight away. There is no box: the text grows to the right, which suits labels of unknown length. On an endless board it wraps only at return. On paper with edges (PDF and picture pages, blank pages, notes) it also wraps at the right edge of the text printed on that page, or at the edge of the paper if there is none or the click is to the right of it. |
| Click or tap an answer line of a PDF | The text sits on the line. In a row of evenly spaced lines, return or reaching the right end goes on to the next line, and so do the up and down arrow keys on the Mac; a later click on another empty line of the row continues the same text. On a single line only the first row is lined up. Drawn, dashed and dotted lines and runs of underscores or full stops are recognized. Lines of tables and boxes, and lines on scanned pages, are not, and a click there works as on blank paper. |
| Drag diagonally | The dragged width is the box width and text wraps at its edge; the box grows down with more text and never covers it. A drag narrower than two characters counts as a click. |
| Click existing text | Selects it: a frame with handles; it can be dragged right away. An unselected box can also be dragged straight away. |
| Double-click existing text | Edits it, with the caret where you clicked. |
| Esc | Ends editing and leaves the box selected, with a blue frame and handles. While typing there is only the caret and no frame (on touch devices, a dragged box has a faint edge). |
| Click elsewhere | Ends editing or clears the selection. An empty box is not kept. |

A selected box is moved by dragging it. Return edits it and Delete removes it. To resize it:

- Mac: a corner dot scales the box and its text in proportion; the left and right sides change only the width, and the text rewraps.
- Touch devices: eight handles at the corners and edges resize the box like a window. The type size stays the same, and the bottom edge cannot go above the last line.

Right-click text (on the Mac, with any tool) or hold it (on touch devices) for 编辑文字 (Edit text), 剪切 (Cut) `⌘X`, 拷贝 (Copy) `⌘C`, 复制 (Duplicate) `⌘D` and 删除 (Delete). Copied text shares the clipboard with ink copied by the lasso; paste it with `⌘V`.

The text options are in the strip under the tools on the Mac, and in the format bar above the box on touch devices:

| Control | Description |
| --- | --- |
| Size (an icon and a number, such as `18`) | Four steps; the menu previews each at its own size. `⌘+` / `⌘−` step through them. The number is the real type size, so on a PDF it shows whether the text matches the body text. |
| Bold `B` | While editing, only the selected characters (`⌘B`); with the box selected, the whole box. |
| Color | Black, white, red, orange, green, blue. |
| Delete (trash) | Deletes the box; undo brings it back. Shown while the box is selected; on the Mac also while typing, on touch devices not. |

On the Mac, with the text tool chosen and no box yet, the strip sets the size, bold and color of the next box.

The size of a new box follows what is already around it, checked in this order:

1. Starting below or to the right of existing text (within one and a half lines): the same size and color, as if continuing it.
2. On a PDF page: the size of the text next to the click, first to the left on the same line, then right above or below it. With no text nearby, the size of that page's body text. Scanned pages are estimated from the line spacing, or 12 pt when that fails.
3. Next to handwriting: about the height of the handwriting nearby.
4. Otherwise: about 17 pt on screen, whatever the zoom.

Rules 2 to 4 are then scaled by the size step chosen last. The color of a new box is the color chosen last; before any choice it is white on a dark page or photo and black elsewhere.

- Every device follows, while typing. Pinyin still being composed is not sent. A box is edited on one device at a time; the others show 「<name> 正在编辑」 (<name> is editing) next to it.
- Creating, editing, moving, resizing, formatting and deleting are each undone in one step.
- The select tool and the lasso select text boxes together with ink. The eraser does not erase text; remove it with the trash in the strip or the format bar, the right-click menu, Delete or the lasso.
- iPad: Apple Pencil writing inside an open box is turned into text by iPadOS Scribble (Settings → Apple Pencil → Scribble). When the on-screen keyboard appears, the board moves up so the text being typed is not covered.
- Export: PDFs contain real text that can be selected, copied and searched, with only the characters used embedded. The Mac uses PingFang, and the screen uses PingFang for Latin letters too, so exports match the screen. PNG export draws text the same way as PDF.

### Pictures

Pictures lie on the page, below ink and text, so they can be written on. A newer picture covers an older one.

| To add a picture | |
| --- | --- |
| `⌘V` (Mac) | Puts it at the pointer, or in the middle of the visible page when the pointer is not on a page. |
| Drop picture files on the page (Mac) | Puts them where they are dropped. With the library, a panel or a dialog open, they become document boards instead; see [Documents](#documents-pdf-and-images). |
| Hold a finger on the page (touch devices) | The menu has 粘贴 (Paste) and 插入图片… (Insert picture: photos, camera, files). When the system does not allow reading the clipboard, use 插入图片…. |

A picture keeps its own size unless it is wider than 60 % of the page or taller than the page, in which case it is scaled down. It is selected right away.

To select a picture, click it with the select tool on the Mac, or tap it with a finger on a touch device, with any tool in hand (with 用手指绘图 (Draw with finger) on, fingers write, so use the lasso). A finger drag turns the page until the picture is selected, and moves the picture afterwards. The Pencil still writes on it. Tap outside the picture, or tap the picture once more, to deselect it.

| Action | Effect |
| --- | --- |
| Drag | Moves it. Near the middle of the page, the page margins and the edges of other pictures it catches, and a line appears; hold `⌘` on the Mac to prevent this. The middle of the picture stays on the page, and dragging across the gap moves it to the next page. |
| Drag a corner | Scales it in proportion. |
| Drag a side | Inward crops that side. Outward first shows what was cropped, then enlarges the picture in proportion. Very small pictures have only the corners. |
| Double-click (on touch devices, double-tap or tap 裁剪 (Crop)) | Crops: drag the frame to change the area, or drag the picture inside it. 完成 (Done), `return` or a click outside the picture finishes; 取消 (Cancel) or `Esc` discards. |
| 旋转 (Rotate) | Turns it 90° clockwise. |

What reaches past the edge of the page is neither shown nor exported, but the picture is kept whole and shows again when it is dragged back. On the Mac the options strip has 裁剪 (Crop), 向右旋转 (Rotate right), 锁定 (Lock), 复制 (Duplicate) and 删除 (Delete), and the right-click menu and `⌘X`, `⌘C`, `⌘D` and `⌫` work too. Touch devices have a bar under the picture, with 剪切 (Cut), 拷贝 (Copy) and 复制 (Duplicate) under 更多 (More). The erasers do not erase pictures.

**Groups.** Ink written on a picture forms a group with it: it moves, scales, turns, duplicates and is deleted with the picture, in one undo step. What was already on the page, or lies covered by the picture, does not join.

| Action | Effect |
| --- | --- |
| Click or tap anything in a group | Selects the whole group. With only a picture and ink in it, the sides still crop the picture and leave the ink in place; a group with a text box or several pictures has only the corners. |
| Double-click on the Mac, tap again on touch devices | Goes into the group and selects that one item; click outside to leave. A third tap deselects it. |
| 分组 (Group), `⌘G` on the Mac | With two or more items selected. There is one level: when a selected item is in another group, that whole group joins. The lasso selects only what it circles. |
| 取消分组 (Ungroup), `⇧⌘G` | With a group selected. Ink that was ungrouped does not join again on its own. |

On touch devices both are under 更多 (More) on the bar.

**Locking.** Locked content behaves as if printed on the page: it cannot be selected, circled or erased, a finger drag across it turns the page, and the pen writes on it as usual. To unlock, right-click it, or touch and hold it on a touch device, and choose 解锁 (Unlock). With 用手指绘图 (Draw with finger) on there is no such menu; turn it off first. Clearing the board also deletes locked content.

JPEG, PNG, GIF (first frame only), WebP, HEIC and others are supported. Pictures can be added while disconnected and are sent to the other devices on reconnection; HEIC and a few other formats need the connection to the Mac.

### Erasers

Choose the eraser in the eraser panel; the choice is remembered on the device. Neither eraser has a manual width. Widths are in screen pixels, so erasing is finer when zoomed in.

| Eraser | Behavior | Diameter |
| --- | --- | --- |
| Object (default) | Deletes the stroke it touches. If the pixel eraser has already split a stroke into separate pieces, deletes only the touched piece. | 6, at any angle |
| Pixel | Removes the swept area and keeps the rest. | Set by the Pencil's altitude angle when the Pencil lands |

The pixel eraser's diameter follows `ERASER_CURVE` in `packages/inksync/inksync/web/input-erase.js`, measured from native PencilKit. Values between the points are interpolated linearly.

| Altitude angle | 90° | 80° | 68°–37° | 35° | 32° | 28° | ≤ 25° |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Diameter (screen px) | 6 | 7.5 | 16.5 | 35 | 52 | 75 | 81 |

- The width is fixed when the Pencil lands and does not change during the stroke; the hover cursor still follows the tilt. A normal writing grip is about 50°, which gives 16.5. A mouse or a finger has no tilt and uses the 50° value.
- The angle is computed from `tiltX`/`tiltY` (Pointer Events Level 2) with the formula in the specification's appendix. `altitudeAngle` is used only when both are 0, because browsers without tilt support report π/2 (upright) for it.
- The pixel eraser records the swept area as a mask on the stroke (`m` in the file format). Rendering and PDF export cut the mask out of the outline, so the ink stays vector.
- When one stroke's mask exceeds a size limit even after thinning, the stroke is replaced by the pieces that remain, keeping its stacking order. One drag is one undo step.

Erasing cost depends on the swept area, not on the number of strokes: strokes are indexed on a 256-unit grid, only dirty rectangles are repainted, and the operations of one drag are sent once per frame. Dirty-rectangle repainting matches a full repaint pixel for pixel.

| Board size | Eraser | One sweep, before → after |
| --- | --- | --- |
| 3000 strokes | Object | 438 ms → 4.4 ms |
| 3000 strokes | Pixel | 465 ms → 13 ms |
| 6000 strokes | — | 854 ms → 28 ms |

Measurements and details: [docs/eraser.md](docs/eraser.md), [docs/format.md](docs/format.md).

### Mouse, trackpad and keyboard

| Input | Action |
| --- | --- |
| Left button | Write |
| Middle button, right button, or held Space | Pan |
| Wheel | Scroll |
| ⌘/Ctrl + wheel | Zoom |
| Trackpad pinch | Zoom |
| `V` `P` `M` `H` `E` `T` | Select, pen, marker, highlighter, eraser, text |
| `⌘Z` | Undo |
| `⌘⇧Z` / `⌘Y` | Redo |
| `⌘0` | Actual size (100%) |
| `⌘+` / `⌘-` | Zoom in / out |

- Pinch zoom works in both event models: Chrome and Firefox send `ctrl + wheel`; WebKit (Safari and the packaged app's `WKWebView`) sends `gesturestart`/`gesturechange`/`gestureend`. On the wheel path, one event's `deltaY` is clamped to 25, because a trackpad reports a few pixels per event and a mouse wheel notch reports 100.
- Shortcuts and Space-to-pan are ignored while a text field has focus, so `⌘Z` there undoes typing.
- Clearing a board (「清空这块白板」), deleting a board permanently, emptying the trash and deleting a folder ask for confirmation; the confirm button uses the warning color. Moving a board to the trash does not ask, because the board can be restored from the trash.

### Board settings

In the Mac window and in desktop browsers, clicking 白板设置 (Board settings) opens a panel under the button. Clicking outside, pressing Esc, or clicking the button again closes it. Touch devices do not have this panel; the background and clearing are in [更多 (More)](#toolbars). The panel shows these sections, depending on the device:

| Section | Content | Shown on |
| --- | --- | --- |
| 背景 (Background) | 空白, 方格, 横线, 点阵 (blank, grid, lines, dots) | Devices with the Board settings permission; on document boards it is called 空白页的背景 (background of blank pages), and the pattern shows only on added blank pages |
| 这台 Mac (This Mac; 这台设备, this device, in a desktop browser) | The 文字工具 (Text tool) switch and, on document boards, the 页码滑条 (page scrubber) switch; they apply to this device only | The Mac window and desktop browsers |
| 浏览器访问权限 (Browser access) | Switches for other devices' permissions: 管理白板, 设置白板, 清空白板, 导出白板; see [Permissions for other devices](#permissions-for-other-devices) | The Mac window |
| 存储位置 (Storage) | The storage directory, with 更改… (Change) and 在访达中显示 (Show in Finder) | The Mac window |
| 首页 (Home) | Whether other devices open the whiteboard or an app; see [docs/embed.md](docs/embed.md) | The Mac window, when apps are installed |

At the bottom of the panel, 清空白板… (Clear board; needs the Clear board permission) is on the left, and 所有设置… (All settings; needs the Manage boards permission) on the right opens the library at its settings.

### Settings in the library

设置 (Settings) at the bottom of the library's sidebar shows the app's settings on one page, without opening a board. In the Mac window: 已配对设备 (Paired devices: rename, remove, and the links to add a device, install the iPad shell and save the profile), 浏览器访问权限 (Browser access), 存储位置 (Storage), 反馈 (Feedback; see [Submitting feedback and copying the log](#submitting-feedback-and-copying-the-log)) and, when apps are installed, 首页 (Home). On other devices the page shows the connection: the Mac's address. The iPad shell has 已配对设备 (Paired devices); once paired, also PDF (automatic download, space used) and iPad App (version, update), and otherwise 换一台 Mac (Switch Mac). The board settings panel keeps the same switches for quick changes.

### Board kinds

The kind is chosen when a board is created and cannot change. In 新建白板 (New board), 笔记 (Note, extends downward) creates a note board and 白板 (Board, extends in four directions) creates an infinite board; a document board comes from an imported PDF or image.

| Kind | Extent | Initial view |
| --- | --- | --- |
| Infinite board (四向延伸) | Infinite in all four directions; zoom 0.05×–8× | Fit to content on the Mac, 1:1 on the iPad |
| Note board (向下延伸) | One page wide (1000 units), infinite downward | Page width, at the top |
| Document board (beta) | Fixed, from a PDF or an image | Page width, first page |

- On a note board, ink cannot go outside the page; dragging at the edge turns the page, and the view cannot scroll past the first page.
- Page turns continue by inertia above about 350 px/s. When a page nearly fills the width, zoom snaps to page width on release.
- 回到内容 (Back to content) is in the zoom percentage's menu, and on touch devices without the tool picker in 更多 (More).

### Library

白板库 (Library; on the left of the title bar on the Mac, at the top left on the iPad) opens the library. It needs the Manage boards permission. It opens at the folder that holds the current board (or at 最近, Recent, when the board is in no folder), with the current board selected.

The back button shows the name of the board being edited (for example 「‹ 物理笔记」). Clicking or tapping it closes the library and returns to that board; a long name is cut short. If another device switches boards while the library is open, the button switches to that board. On the Mac it is at the top of the sidebar, next to the window buttons; its tooltip shows the full name. On the iPad it sits on its own row above the large title, like the system navigation bar.

**Sidebar**

| Item | Content |
| --- | --- |
| 最近 (Recent) | Every board by modification time, grouped into 今天 (Today), 本周 (This week) and 更早 (Earlier). The groups follow the date and time zone of the device: 今天 starts at midnight, 本周 is the six days before today (seven days with today, not the calendar week), and everything before that is 更早. On the Mac, the groups move on at midnight while the library stays open. |
| 全部白板 (All boards) | Every board, with the count. |
| 文件夹 (Folders) | One row per folder with its count, sorted by name. On the iPad the last row is 新建文件夹 (New folder), and the 文件夹 heading is hidden while there are no folders. |
| 应用 (Apps) | One row per installed app; lists the app's boards page by page and opens them read-only. Shown only when apps are installed. |
| 回收站 (Trash) | Boards moved to the trash, with the count. |

On the iPad, the button at the top left hides and shows the sidebar. On a narrow screen it starts hidden and closes again after a row is chosen.

**Header**

- The title, followed by 已选择 N 项 (N selected) when several boards are selected. On the iPad, the title is on its own row, below a row with the back button, the search field, the view and sort menu and 新建白板.
- View: icons (thumbnail grid) or list. On the Mac, the list has name, modification time (deletion time in the trash), folder and kind columns; on the iPad, name, folder and modification time. Remembered on the device. On the iPad, view and sort share one menu, and its button shows the icon of the current view.
- Sort: 修改时间 (Date modified), 名称 (Name) or 手动排列 (Manual), remembered on the device. 最近 and the trash have no sort menu. On the Mac, the sort order is behind an icon button, and search results are always sorted by modification time.
- Search: matches the name, the default name, the folder and the document's original file name across all boards, and shows a flat list. Escape clears the search. On a narrow iPad screen, such as in Split View, the search field is reduced to an icon; tapping it opens the field across the top row, and 取消 (Cancel) clears and closes it.
- 新建白板 (New board): a popover with the same three items on the Mac and the iPad: 白板 (Board, extends in four directions), 笔记 (Note, extends downward) and 导入 PDF 或图片… (Import PDF or image). A board created inside a folder goes into that folder. The trash has 清空回收站 (Empty trash) instead: on the Mac at the top of the list while the trash is not empty, on the iPad in place of the button. On a narrow iPad screen, both buttons show only an icon.

**Board cards** show the thumbnail, the name and the time of the last stroke: today shows only the time, yesterday shows 昨天 (yesterday) and the time, and this year omits the year. VoiceOver also reads the kind (board, note or document). Unnamed boards show a default name (白板, 笔记). Boards created from a PDF or an image are named after the file, without the extension.

| Action | Mac | iPad |
| --- | --- | --- |
| Select | Click; ⌘-click adds or removes | — |
| Open | Double-click, or select and press Return or ⌘O | Tap |
| Menu | Right-click | Long-press without moving, then release |
| Drag | Press and drag | Long-press, then move |

The board menu:

| Item | Detail |
| --- | --- |
| 打开 (Open) | Opens the board. |
| 重命名 (Rename) | Turns the name into a text field. Return or clicking elsewhere commits, Escape cancels, and an empty name returns to the default. Return and Escape during IME composition are left to the input method. |
| 移到文件夹 (Move to folder) | Each folder, 不放在文件夹中 (not in a folder), and 新建文件夹 (New folder), which creates a folder, moves the board into it and starts editing the folder's name. On the Mac, up to 8 folders are listed directly in the menu under this heading; with more folders, and on the iPad, they are in a submenu. |
| 复制 (Duplicate) | Makes a copy with the same ink, background and folder, right after the original. Its name is the original's name followed by 「 副本」 (copy), for example 「讲义 副本」; a document board is copied with its original file. The current board does not change. |
| 导出… (Export) | Switches to the board and opens the export dialog; needs the Export board permission. |
| 移到回收站 (Move to Trash) | Does not ask for confirmation. |

With several boards selected, the menu has only 移到文件夹 and 移到回收站, which apply to all of them. Any board can be renamed without switching to it; only the list is broadcast.

Right-clicking the background opens a menu with 新建白板 (New board, ⌘N), 新建文件夹 (New folder, ⇧⌘N), 导入 PDF 或图片… (Import PDF or image, ⌘I), and 以图标显示 / 以列表显示 (as icons / as list). Other keys:

| Key | Action |
| --- | --- |
| Return, ⌘O, ⌘↓ | Opens the selected board |
| Tab | Moves the focus through the sidebar, the header and the boards; Return opens the focused board |
| ⌘⌫ | Moves the selected boards to the trash |
| ⌘F | Moves to the search field |
| Esc | Clears the selection; pressed again, closes the library |

**Folders** are one level deep and are listed in the sidebar.

- To create a folder on the Mac, click **+** next to 文件夹 in the sidebar, or press ⇧⌘N. On the iPad, tap 新建文件夹 (New folder), the last row of the folder list. As in Finder, the new folder's name field is selected for editing with the default name 「未命名文件夹」 (Untitled folder): type a name and press Return, or click elsewhere. Esc keeps the default name. A name already in use shows 「已存在同名文件夹」 (a folder with that name exists) and, after Return, stays in edit mode.
- A folder's menu (right-click, or long-press on the iPad): 重命名 (Rename), 在此新建白板 (New board here), 删除文件夹 (Delete folder). Double-clicking a folder also renames it; Esc cancels.
- A folder's name is its identity. Renaming a folder renames it on every board inside; a name already in use is rejected.
- Deleting a folder asks for confirmation. Its boards are not deleted: they stay in 全部白板 and are no longer in any folder. Boards in the trash keep the folder's name and go back into a recreated folder when restored.

**Dragging** a card organizes boards; in the list view, drag the thumbnail at the start of the row. Dropping one of several selected boards on the sidebar moves all of them.

| Drop target | Result |
| --- | --- |
| A folder in the sidebar | Moves the board into the folder. |
| 全部白板 in the sidebar | Moves the board out of its folder. |
| 回收站 in the sidebar | Moves the board to the trash. |
| Between two boards | Reorders. Only with the 手动排列 (Manual) sort, outside 最近 and the trash, and without a search; other cards move aside only after the pointer rests in one place. |
| Near the top or bottom edge | Scrolls the list. |

- With a mouse or trackpad, a drag starts after the pointer moves a few pixels. A finger or Pencil starts a drag by moving sideways or by holding the card still for half a second, as a long press on iOS; a shorter tap opens the board, and a vertical swipe scrolls.
- The order is stored in `space.json` on the Mac, so it is the same on every device and survives restarts.
- Dragging uses pointer events, not browser drag and drop, which iOS Safari does not implement. Timings and spring curves are at the top of `static/js/dragsort.js`.
- `static/lab/drag.html` is a standalone copy for tuning those values on an iPad. It is available only when running from source; the packaged app excludes `static/lab/`.

**Trash.** Boards moved to the trash appear under 回收站 in the sidebar, sorted by when they were moved there, with that time on the card. Their menu has 恢复 (Restore, back into the original folder) and 永久删除 (Delete permanently); 清空回收站 (Empty trash) deletes all of them permanently. Dragging a board from the trash onto a folder or 全部白板 in the sidebar also restores it there. Boards in the trash for more than 30 days are deleted permanently when the app starts and once an hour while it runs. A board in the trash is never the current board: deleting the current board switches every device to the first board not in the trash, or to a new blank board. Opening a `.wbz` file of a board in the trash from Finder restores it.

### Documents (PDF and images)

Drop a PDF or an image onto the window, choose 导入 PDF 或图片… (Import PDF or image, ⌘I) in the library's background menu or in the 新建白板 (New board) panel (the way to import on the iPad), or open the file with the app from Finder, to create a document board (beta). The pages are laid out on the canvas, and connected devices switch to the new board.

- Several files can be dropped or chosen at once. Each becomes a new board, and the view ends on the last one.
- A PDF with more than one page first opens the import dialog. The left column shows a thumbnail of each page; click one to select or deselect it. On the right choose 全部 (all), 页码 (page numbers, called 范围 on touch devices, written as in export, for example `3-15` or `1-3, 8`) or 所选的页 (selected pages); tick 每页后面加一页空白 (add a blank page after each page) to follow every page with a blank page of the same size. The button reads 导入 N 页 (import N pages); 取消 (Cancel) or Esc creates nothing. A one-page PDF or an image becomes a board directly.
- A picture dropped on an open board goes onto that page instead of a new board, and the overlay reads 「放到白板上」 (put on the board); see [Pictures](#pictures). To make a board from a picture, open the library first.
- While other files are dragged over the window, an overlay reads 「导入为新白板」 (import as new board), or 「导入到 <folder>」 (import into) when the library shows a folder.
- Where the new board goes: with the library open, into the folder it shows, or into a sidebar folder the files are dropped on; with the library closed, into the current board's folder. Files opened from Finder likewise go into the folder the library shows, or the current board's folder.

**Page scrubber.** A document board of more than one page has a page scrubber on the right edge for turning to a page quickly:

- It is hidden at first. Scrolling or zooming shows a thin thumb on the right, which fades 1.5 s after the view stops. While hidden it takes no input, so writing near the right edge works as usual.
- Moving the pointer to the right edge on the Mac, or holding the thumb on a touch device, shows the track and a wider thumb. Dragging moves the pages along and shows the page, such as 12 / 300, beside the thumb; releasing stops at the top of that page. Clicking or tapping the track jumps to that page.
- To hide it, turn off 页码滑条 (Page scrubber): under 这台 Mac (This Mac) in the board settings on the Mac, or in 更多 (More) on touch devices. The setting applies to this device only and is remembered; the item appears only on document boards.
- Only fingers and the mouse drag the thumb, and dragging it never writes. An Apple Pencil touching the thumb writes as usual, so writing at the right edge does not turn pages. Page images are loaded once the thumb stops, not for every page passed.

**Blank pages.** When the annotations need more room, add blank pages to a document board. This needs the Manage boards permission:

- Right-click a page on the Mac, or hold a finger still on a page on a touch device (with 用手指绘图, draw with finger, on, the finger writes and a hold does nothing). The menu has 在后面插入空白页 (insert a blank page after) and 在前面插入空白页 (insert a blank page before); on a blank page it also has 删除这一空白页 (delete this blank page), which asks first because the ink on it goes too. Pages of the original cannot be deleted.
- 更多 (More) on touch devices has 在这一页后面插入空白页 (insert a blank page after this page), which adds one after the page in the middle of the screen.
- A blank page has the size of the page next to it and the pattern of the board's 背景 (Background) setting. Later pages move down with their ink, every device sees the new pages at once, and undo history is cleared after a page is added or deleted.

**Opening files from Finder.** The packaged app is listed under “打开方式” (Open With) for PDF, png, jpeg, gif, bmp, webp and tiff files as an alternative app, so it does not replace the default app. `.wbz` files belong to the app and open with a double-click.

| File | Result |
| --- | --- |
| PDF or image | A new document board, as when the file is dropped onto the window; a PDF with more than one page opens the import dialog first. |
| `.wbz` in the current storage directory | Switches to that board. |
| Other `.wbz` (for example from `backups/`) | Imported as a new board; the original file is not changed. A board that cannot be read completely opens read-only. A document board also needs its original in the `docs/` folder of the same storage directory. |

| Item | Detail |
| --- | --- |
| Formats | PDF, png, jpg/jpeg, gif, bmp, webp, tif/tiff |
| Limits | Up to 400 pages per board, blank pages included; the import dialog lists the first 5000 pages of a PDF, and a longer PDF gets a message to split it. Uploads up to 256 MB |
| Not supported | Password-protected PDFs |
| Original file | Copied unchanged into `docs/` in the storage directory; never modified |
| Ink | Vector data in the board's `.wbz` file; written only on the pages: a stroke starting in the gap between pages or outside them draws nothing and moves the view instead, and ink running past a page edge is not shown, as in export; the view stops at the first and last page |
| Page images | Rendered on the Mac per zoom step, only for visible pages |

The export dialog (see [Export](#export)) uses the board's pages: the original pages chosen at import and the blank pages added, in board order. A PDF keeps the original pages with the ink appended; an image becomes a PDF or a PNG at the chosen resolution; blank pages are exported with the board's background pattern.

- In a PDF, ink is appended as vectors and the original content is not re-encoded. The file grows by a few hundred bytes per stroke; a heavily annotated handout grows by a few hundred KB.
- Ink written over a form field or an annotation of the original PDF stays on top in the exported PDF. The field or annotation becomes part of the page there and can no longer be edited, and so do those that it overlaps and covers; the values of form fields remain in the file. Other fields and annotations are unchanged. Exceptions, which can still cover the ink: links, sticky notes, attachments, and annotations that the file stores without a drawing of them.
- Ink in the gap between two pages is assigned to the nearer page; ink outside a page is clipped.

### Export

导出 (Export; on the right of the title bar on the Mac, in 更多 (More) on touch devices) opens the export dialog. It needs the Export board permission. 导出… in a board's menu in the library switches to that board first. The left column of the dialog shows what is exported; the options are on the right.

| Part | Behaviour |
| --- | --- |
| Left column | When exporting pages, a thumbnail of every page with a checkbox pill showing the page number, for example `1 / 7`; on the Mac a selected page has a blue ring. Tap a page to select or deselect it; 页面 (Pages) then switches to 所选的 N 页 (the N selected pages). Above the pages are the number of selected pages (已选 2 / 7 页 on the Mac) and 全选 (Select all), which reads 取消全选 (Deselect all) once every page is selected; on touch devices also 当前页 (Current page). For 整张长图 it shows a preview of the whole board, and for WBZ the file name. |
| 格式 (Format) | PDF, PNG, or WBZ. With PNG, one selected page gives one PNG file and several give a ZIP with one PNG per page, named in page order. WBZ is the board file: it downloads the board's `.wbz` file unchanged; opening it in the app (double-click on the Mac) opens the same board. The export button follows the format: 导出 PDF, 导出 PNG or 导出 WBZ. |
| 版式 (Layout, infinite and note boards; 范围 on touch devices) | 按页 (by page) exports pages; 整张长图 (one long image) exports the whole board without pagination as one PDF page or one PNG, the size of all the ink plus a margin. |
| 页面 (Pages) | 全部 N 页 (all N pages); 当前页 (current page), the page in the middle of the view (above the left column on touch devices); 页码 (page numbers, 范围 on touch devices) with the pages typed in the field, such as `1-5, 8, 11-13` (separated by `,` `、` `;` or spaces); or 所选的 N 页, the pages picked in the left column. The field and the thumbnails follow each other. A page number that does not exist shows a message under the field and disables the export button. |
| 清晰度 (Resolution, PNG only) | 标准 150 dpi, 高 300 dpi (default), 最高 600 dpi. The pixel size is shown next to it (below it on touch devices), lowered as the server does above 40 million pixels. |
| 纸张 (Paper) | 跟随内容 (follow content, the default): each page's paper is its frame plus a margin, so the writing keeps its size. A4, A3 or Letter: portrait sheets, with each frame scaled to fit. |
| 分页 (Pagination) | Number of pages (自动分成 N 页, or 手动分成 N 页 after adjusting), and 调整… (Adjust) to adjust them. |

- One board unit prints as 1 pt, so a page shows the ink at the size seen at 100% zoom. PDF pages are vector and stay sharp at any zoom; PNG pages are rendered at the chosen resolution, however far the board is spread. The ink in a PDF or PNG has the same shape as on screen.
- Automatic pages: an infinite board is read from top to bottom. Each page is as wide as the writing in that part of the board and is cut between lines where possible. A note board is cut by paper length, between lines where possible. A document board uses the pages of its original.
- 调整… shows the page frames on the board: drag a frame to move it, drag a corner to resize it (with A4, A3 or Letter the paper's proportions are kept), and use the delete button to remove it. Drag on the board outside the frames with one finger, the Pencil or the mouse to draw a new frame; with A4, A3 or Letter it has the paper's proportions, portrait or landscape by the shape of the drag. 清空 removes all frames, 添加一页 adds a page in the middle of the view, 自动分页 restores the automatic pages, and 完成 returns to the dialog. Two fingers, the scroll wheel and the trackpad still pan and zoom the board; nothing is drawn while adjusting.
- In the Mac window the file is saved through the save dialog; elsewhere it is downloaded (the iPad shell opens the share sheet).

## Permissions for other devices

Any device that opens the address can write. Every other action must be granted on the Mac in board settings (白板设置), one permission at a time. None is granted by default. A [paired](#pairing-with-an-ipad) iPad has all of them.

| Permission | Allows | Enforced at |
| --- | --- | --- |
| Manage boards (管理白板) | Open the library; switch, create, duplicate, rename, file into folders, move to the trash, restore, delete permanently, create from a PDF or image, add and delete blank pages on document boards | `/api/info`, `/api/boards`, `/api/thumb`, uploads and staging under `/api/doc`, `/api/board/<id>/pages`, and the matching WebSocket operations |
| Board settings (设置白板) | Change the background | `meta` operations |
| Clear board (清空白板) | Erase a whole board at once | `clear` operations |
| Export board (导出白板) | Download a whole board, including the original file | `/api/export` |

- Permissions are decided from the TCP peer address. Loopback and the Mac's own LAN addresses have every permission. The User-Agent and the `role` in the WebSocket handshake are not used, because a client can set them freely. A WebSocket's permissions are fixed when the connection opens.
- Every request's source is checked too: requests from other web pages in a browser (carrying another site's `Origin`), and requests whose `Host` is not an IP address, `localhost`, `*.local` or this machine's host name, get 403. Otherwise any web page open on the Mac could read or delete boards with this machine's permissions. To open the whiteboard under another name (for example a VPN domain), add it to `allowed_hosts` in the config file (`~/Library/Application Support/Whiteboard/config.json`), for example `"allowed_hosts": ["mac.example.ts.net"]`, then restart the app. Details: [docs/protocol.md](docs/protocol.md#request-sources).
- Writing is always allowed: the page, the WebSocket, page images, the profile and diagnostics reports need no permission.
- The page receives the granted permissions in a `data-perms` attribute and shows only the allowed entries. This only affects the display; the server enforces the permissions.
- Update checks and the storage directory choice use the local pywebview bridge, which other devices cannot reach. 连接其他设备 (Connect other devices) therefore appears only in the Mac window, and 关于白板 (About) and 检查更新… only in its menu bar.

## Data

### Storage layout

The default storage directory is `~/Library/Application Support/Whiteboard/boards-data`. Change it in board settings.

```
boards-data/
  boards/<id>.wbz        one file per board
  index.sqlite           index of the board list (rebuildable)
  space.json             order, folder names and the current board
  spaces/<app name>/     boards of installed apps, same layout
  apps/<app name>/       installed apps (see docs/embed.md)
  thumbs/<id>.png        library thumbnails
  docs/<id>.<ext>        original file of a document board
  backups/upgrade/       copies made before a new version first runs
  backups/locked/        copies made before editing a read-only board
```

| Path | Details |
| --- | --- |
| `boards/<id>.wbz` | Points are quantized, delta-coded and varint-packed; the file is zlib-compressed. Format: [docs/format.md](docs/format.md). |
| `index.sqlite` | Rebuilt from the `.wbz` files at the next start if deleted. At startup files are checked against the index by modification time, so files changed or added while the app was closed are picked up. |
| `space.json` | Order, folder names and the current board. If deleted, the order falls back to last update; folders that contain boards are recovered, empty folders are not. |
| `spaces/<app name>/` | Kept when the app (`apps/<app name>/`) is removed, and back when an app of the same name is installed again. |
| `thumbs/<id>.png` | Uploaded by the Mac. Document boards have none; their first page is used. |
| `docs/<id>.<ext>` | Read-only; deleted when the board is deleted permanently. |

The server saves changes every 3 seconds, and once more when the window closes or the process is interrupted (Ctrl+C).

### Read-only boards

A board whose file cannot be read completely (damaged, partly unreadable, or written by a newer version) opens as a read-only board.

- The readable content is shown, and the file is never overwritten. The warning appears once per board each time it opens.
- A device with the manage boards permission can choose 仍然编辑 (Edit anyway) after a warning. The original file is first copied to `backups/locked/`.
- When the file is missing or cannot be opened for the moment, 仍然编辑 is not offered. The board becomes editable within seconds once the file is back.

Details: [docs/format.md](docs/format.md).

### Backups

On the first launch after a version change, `boards/`, `docs/`, `index.sqlite`, `space.json` and `spaces/` (whichever exist) are copied to `backups/upgrade/<time>_<old version>_to_<new version>/` before anything else is touched. Unchanged files are stored only once. The latest 5 copies are kept, plus the first one of each of the last 7 days and 8 weeks with a copy; fewer on disks without hard links, such as exFAT. Files in `apps/` are not copied. To restore one, see [docs/format.md](docs/format.md#backups).

When upgrading from 1.0.x to 1.1 the storage directory must be converted first (see [docs/format.md](docs/format.md#reading-10x-files)); if the backup fails then, the app does not start and shows the reason. Opening a directory converted by 2.0 with 1.0.x is not supported; to go back to 1.0.x, use the copy in `backups/upgrade/`.

To check your boards before upgrading, run `python tools/check_boards.py`.

## Offline and reconnection

- Each stroke drawn while offline is stored in IndexedDB as soon as it is finished, so an immediate page reload or a crash does not lose it. They are sent in order on reconnect, and each step takes effect once.
- Ink written offline goes to the board it was written on, even if the Mac has moved to another board. If the Mac refuses it (for example, because the board was deleted for good or the device was away for more than 30 days), it stays on the device, the page says why, and it is sent again later.
- When a text box edited offline conflicts with another device, both edits are merged in the same box: position, size, font size, colour, bold and text are each merged on their own. Small edits from both sides are kept; where both changed the same place, the two texts stand next to each other. When both sides changed much of the same passage, some characters can be lost. A box that someone else deleted comes back if it was edited offline.
- A reconnecting client sends its epoch and sequence number. A restarted server has a new epoch and sends the whole board, so the iPad never keeps stale or blank content.
- When the Mac is off, asleep or on another network, an open board shows 找不到 Mac (Mac not found) within about 10 s and stays writable. It reconnects by itself; 重试 (Retry) in the panel under the connection icon at the top left tries at once. A page that was only partly loaded shows the same message and loads again when the Mac is back.
- The iPad shell opens without the Mac too. It shows the last board; in the library, every board that was opened on this iPad can be opened and written on, with every PDF page sharp, and boards that were never opened are dimmed. The changes are sent to the Mac on reconnection.
- Resizing or rotating repaints everything; panning and zooming repaint only the strokes in view.
- Thumbnails frame the content with a margin.

> **Note**
> `http://*.local` is not a secure context, so Service Workers are unavailable and a browser cannot open the page while the server is not running; Safari shows its own error page. The iPad shell carries the page and is not affected; a shell that has never connected to a Mac shows 找不到 Mac (Mac not found) and connects by itself when the Mac is back. A server restart while the page is open is handled.

## Troubleshooting

### Submitting feedback and copying the log

提交反馈… (Submit Feedback…) and 拷贝最近的日志 (Copy Recent Log) are in the 帮助 (Help) menu of the Mac and under 设置 (Settings) → 反馈 (Feedback) in the library. On the iPad they are in the … menu of the tool picker (更多 (More) on the plain toolbar).

Write a sentence and submit it. A screenshot and the last 30 minutes of the Mac's log are attached unless cleared; tap the screenshot to enlarge it. The window closes at once. The feedback is stored on the Mac first and then sent to a private repository of the maintainer; without a network it is sent when the network returns. Sending uses the [GitHub CLI](https://cli.github.com) (`gh`) that is logged in on the Mac, and needs write access to that repository. When the login has expired, the message has a 登录… (Log In…) button. Feedback that has not been sent is listed under Settings → Feedback.

The iPad can submit while the Mac is not connected: the feedback is stored on the iPad and handed to the Mac on reconnection. If the iPad is short of storage, only the text is kept. The screenshot shows the whole window on the Mac, and the board without the toolbars on the iPad and in a browser.

The log contains the computer name, local network addresses and board names. Send a copied log only to someone trusted.

### Diagnostics panel

Open the diagnostics panel in any of these ways: in the Mac window, click 连接其他设备 (Connect other devices) three times; on the iPad, tap the connection icon at the top left three times; in a desktop browser, click the red dot next to the board name three times while it shows; or add `?debug=1` to the address. It shows frame rate and longest frame gap, render time, sample rate, strokes started, strokes interrupted by the system, event intervals, disk write times, and the Pencil's raw tilt and altitude readings with the angle in use.

While the panel is open, stutter reports are also sent to the Mac's terminal. Page errors are sent in any case, including errors in event handlers. After a page loads a board, a text box that is fully on screen but was not drawn is reported as 载入白板后有文字框没画出来. Each line carries the reporting device's address and browser identifier. Read the `[诊断]` lines in the Mac terminal or log (`~/Library/Logs/Whiteboard.log`, each line starts with the date and time):

| Pattern | Cause |
| --- | --- |
| Long 最长帧 (longest frame), short 事件间隔 (event interval) | Something blocks the main thread. |
| Normal 最长帧, long 事件间隔 or rising 中断 (interruptions) | A system gesture is taking the events. |

A page in the background pauses `requestAnimationFrame`; those gaps are excluded from the reports.

### Loupe appears or strokes disappear

The page already suppresses selection and long-press menus, cancels touch events in the capture phase (as in [excalidraw#4705](https://github.com/excalidraw/excalidraw/pull/4705)) and clears the selection when a stroke starts.

**Scribble** works at the system level and is outside the page's control. It takes Pencil input when it detects handwriting, which looks like a vanished stroke or a selection UI. Lifting and landing the Pencil again quickly triggers it most often. Turn it off:

```
Settings → Apple Pencil → Scribble → off
```

After three consecutive interruptions, the page shows a notice about Scribble. **Settings → Accessibility → Zoom**, triggered by a three-finger double tap, has the same effect and is also outside the page's control.

## Development

### Source tree

```
packages/inksync/   sync component, installable on its own (interface in its README)
  inksync/
    server.py   WebSocket protocol v2; mount(), Spaces, serve_sdk()
    hub.py      runtime of one space: operations, broadcast, saving, unloading, events
    storage.py  board files, the SQLite index, space.json
    policy.py   Principal, Policy, creation rate limits
    codec.py    quantization, delta coding and varint packing for points
    models.py   metadata v2, validation of strokes and operations
    kinds.py    kinds of content (ink, text): checking and saved fields
    netinfo.py  .local host name, LAN addresses, Bonjour registration
    web/        the pad's front end (native ES modules, no build step)
      inkpad.js                    public entry point createInkPad
      pad.js, eraser.js            drawing, erasing, undo, sync, cache, view; no interface
      input.js, input-erase.js,    pointer routing and drawing; the eraser;
        input-gesture.js,          pan / zoom / momentum; fallback for the
        shell-fallback.js          0.9.43 shell
      ruler.js, input-ruler.js     ruler geometry; which fingers move the ruler,
                                   strokes along its edge
      shape.js, shape-fit.js,      shape recognition: the pause and straight
        input-shape.js             lines; fitting the other shapes; when to
                                   judge, dragging, joining arrows
      kinds.js                     kinds of content (ink, text): how each is drawn,
                                   moved, erased and sent
      stroke.js, boardstate.js,    geometry, ordering and spatial index,
        renderer.js, layers.js,    rendering, image layers,
        net.js, cache.js, ...      sync, local cache, export
whiteboard/
  server.py     puts the aiohttp server together: middleware, inksync at /ws, the route modules
  routes/       the HTTP routes, one module per subject
    pages.py    index page, configuration profile, icon, board list and thumbnails
    shell.py    iPad shell: install page, version, IPA download; the QR code
    apps.py     embedding, sketch page, installed apps and their board spaces
    diagnostics.py   build id, server status, diagnostics and recordings sent by pages
    docs.py     document boards: importing, blank pages, rendering
    export.py   paged export and download of board files
    access.py   permission rules; every route asks here
    common.py   app keys, logger and body reading shared by the modules
  hub.py, store.py   the whiteboard extension: following, folders, order, document
                boards, thumbnails, 1.0.x page compatibility and data migration
  config.py     settings file; command-line values that apply to one run only
  backup.py     copies the boards before a new version first touches them
  docs.py       document boards: reading, rendering and exporting PDFs / images
  doc_pages.py  inserting and deleting blank pages in document boards
  inkpdf.py     ink as PDF vector paths
  freehand.py   Python port of perfect-freehand, for export
  annots.py     annotations and form fields under the ink in exported PDFs
  formfields.py  form fields when a PDF is exported page by page
  pdfnames.py   keeps the names in a PDF byte for byte when it is written again
  pdfcopy.py    copies PDF objects without recursion, for documents with many links
  pdfpages.py   copies the selected pages of a PDF and nothing else
  pdfresources.py  finds the shared images and fonts that the selected pages use
  pagecontent.py  what a PDF page leaves unfinished, so that ink can follow it
  emoji.py      draws color emoji for exports, on a Mac
  textpdf.py    text boxes as selectable text in PDFs
  contentkinds.py  kinds of content: how each is exported; new kinds register here
  inkraster.py  ink drawn into images (PNG export, image documents)
  pagination.py automatic page frames for export
  export.py     paged export: selected pages as PDF, a ZIP of PNG files or one PNG
  profile.py    .mobileconfig and icon generation (PNG written in pure Python)
  netinfo.py, codec.py   point to the modules of the same name in inksync (old import paths)
  ipadshell.py  the shell's install page, version endpoint and IPA download
  sparkle.py    Sparkle updates: loading the framework, update channel, Check for updates
  resources.py  paths and logging for source and packaged runs
  runner.py     runs the server in a background thread
  app.py        pywebview window and native file dialogs
  titlebar.py, appmenu.py   title bar of the Mac window; menu bar and About window
  pasteboard.py the clipboard of the Mac, for copying the log from the menu
  web/          front end (native ES modules, no build step)
    static/css/                     styles, one file per area; index.html loads them in cascade order
    static/js/                      interface; the pad is loaded from /inksync/
      app.js                        whiteboard app on top of the pad: library,
                                    settings, import / export, updates
      parts.js                      loads the optional modules; one that fails
                                    does not stop the rest
      ui-feedback.js, feedback-*.js   feedback and copying the log; storing and retrying while the Mac is away
      tools-state.js                the tool in hand and the color and width of each
                                    pen; the only copy on the page
      overlays.js                   the open menus, panels and dialogs: which one is on
                                    top, gets the keys and closes on Esc
      boards.js                     board kind, folder and document in the interface
      ui.js, ui-*.js                chrome, toolbar and tool picker; library,
                                    dialogs, settings, menus
      mac-*.js                      top bar, options strip and hover outline on the Mac
      lasso.js, text-*.js           select and lasso; text tool and its format bar
      picture-*.js                  adding, moving and cropping pictures, and the alignment lines
      selection-*.js                the frame around a selection, and the bar beside it
                                    on touch devices
      ruler-view.js                 how the ruler looks (styles in css/base.css)
    static/lab/                     tuning pages (source runs only)
ipad/           the iPad shell (Swift, project generated by XcodeGen)
extensions/sketch/   Edge / Chrome extension (toolbar popup sketch); only embeds the /sketch page
tools/          check_boards.py (check boards before upgrading) and research scripts
```

### Documentation

| Document | Content |
| --- | --- |
| [docs/protocol.md](docs/protocol.md) | WebSocket protocol |
| [docs/format.md](docs/format.md) | File format |
| [docs/eraser.md](docs/eraser.md) | Pixel eraser measurements |
| [docs/ipad-shell.md](docs/ipad-shell.md) | iPad shell design |
| [docs/recording.md](docs/recording.md) | Input recording |
| [docs/release-checklist.md](docs/release-checklist.md) | Release checklist |
| [docs/sketch.md](docs/sketch.md) | Sketch and the Edge extension |
| [docs/embed.md](docs/embed.md) | Hosting apps in the whiteboard app and embedding the pad |
| [packages/inksync/README.md](packages/inksync/README.md) | The inksync interface: storing and syncing boards on your own server |
| [docs/design/inksync-redesign.zh-CN.md](docs/design/inksync-redesign.zh-CN.md) | inksync 0.2 requirements and spec (Chinese) |

Input recording captures problems that need a real Pencil (pressure, tilt, coalesced samples within a frame, timing around lift-off) on the iPad for replay on a development machine. Open the diagnostics panel and use 录制输入 (Record input) in the bottom-left cell.

### Tests

Each CI job has a `make` target with the same name, so a local run uses the same commands as CI:

```bash
make deps      # test dependencies (from requirements-test.lock) and Chromium
make lock      # regenerate the lock files after editing a requirements*.txt (needs uv)
make fast      # checks + unit + js, no browser
make format    # format the Python code with ruff format
make test      # checks, unit, js, inksync and e2e
make e2e PYTEST_ARGS="-k sync -x"
make webkit    # the tests marked @pytest.mark.webkit, on WebKit (WB_BROWSER=webkit)
make plan FILES="whiteboard/app.py docs/sketch.md"   # which CI jobs a change would run
```

- `make checks` runs ruff with the error-only rules (syntax errors, undefined names), the Python format check (`ruff format --check`) and the checks of `CHANGELOG.md` and commit messages, and checks that the dependency lock files are up to date.

- The end-to-end tests live in `tests/e2e/`, one file per area (sync, input, eraser, gallery, picker, …); shared fixtures are in `conftest.py`, shared helpers in `support.py`, and in-page helpers (`window.__t`) in `probe.js`. Pure calculations that need no page go in `tests/js/` instead.
- The end-to-end tests open two browser pages (the Mac and a touch device) and sync between them. They cover drawing, undo, erasing, clearing, Pencil exclusivity, switching boards, reconnecting with a backlog, folders, read-only boards and the export dialog. They skip themselves if Playwright or the browser is missing.
- `tests/test_compat.py` checks that board files written by earlier versions still read back identically. Do not regenerate the fixture in `tests/fixtures/compat/` with newer code.

### Dependencies

You edit the inputs; everything installs from the lock files generated from them (`tools/lock_deps.py`, `uv pip compile --universal --generate-hashes`, one lock for macOS arm64 and Linux x86_64):

| Input (edit this) | Lock (generated) | Installed by |
| --- | --- | --- |
| `requirements.txt` (the app) + `requirements-package.txt` (PyInstaller, cryptography) | `requirements.lock` | the `package` and `updates` jobs |
| `requirements-test.txt` | `requirements-test.lock` | `make deps`, every test job, the Playwright container |

Packages that appear in both locks have the same version, because the test lock is constrained by `requirements.lock`. Running from source (`start-whiteboard.command`) still installs `requirements.txt` directly.

To add or upgrade a dependency:

1. Edit the input file. To upgrade Playwright, change only its `playwright==` line in `requirements-test.txt`; the CI container image follows the version in the lock.
2. Run `make lock` (needs [uv](https://docs.astral.sh/uv/): `pip install uv` or `brew install uv`). Versions already locked stay put; `make lock LOCK_ARGS="--upgrade-package aiohttp"` upgrades one package, `LOCK_ARGS=--upgrade` all of them.
3. Commit the input and both locks together, in a commit of their own, and merge only when CI is green.

`tests/test_dependency_lock.py` (part of `make checks`) fails when an input changed but its lock was not regenerated. The `package` job writes the installed versions (`pip freeze`) into the run summary.

### CI

`.github/workflows/ci.yml` runs the tests and publishes; `release-tag.yml` tags a new version when `stable` is updated and starts it. The `plan` job (`tools/ci_plan.py`) picks the jobs from the changed files (on a work branch, everything changed since it forked from `dev`), the final `checks completed` job fails if a job that was needed did not run and pass, and the run summary lists each job with the file that pulled it in. The full rules are in [docs/design/ci-and-updates.zh-CN.md](docs/design/ci-and-updates.zh-CN.md) (Chinese).

| Change | Jobs |
| --- | --- |
| Documentation only | `checks` |
| App or inksync code | `checks`, `unit`, `e2e`, `webkit` (+ `js`, `inksync` where they apply) |
| Code that affects packaging (Mac window, menus, Sparkle, …) | also `package`, `ipad` |
| `ipad/` | `checks`, `ipad` |
| CI itself, or an unknown path | all |
| Code merged into `dev` | all tests; nothing is published, and packaging runs only when a change affects it |
| A merge into `dev` whose message contains `[alpha]`, or a `v*` tag | all, then publish an update (`alpha` or `stable`) |

- Pick jobs by hand with `[ci: e2e,webkit]` or `[ci: all]` in the commit message, or with the `jobs` input of a manual run.
- Runs that do not publish rehearse the update publishing at the end of the `package` job: a delta update is generated with a temporary key, its signature is checked, and it is applied to the previous build.
- Failed end-to-end tests upload a screenshot of every open page as the `test-results-*` artifact.

## Non-goals

- **No accounts or passwords.** The premise is a home or office network: any device that can reach the Mac can write.
- **Not designed for many devices.** The main use is one Mac and one iPad. Automated tests cover four devices (simulated Mac, iPad, Android tablet and desktop browser) writing at once, reconnecting, and changing the same text box at once; more devices have not been tested.
