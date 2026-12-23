# Changelog

This file lists the notable changes to the board app and to inksync. The section of a version is used as its GitHub release notes and is shown in the in-app update dialog. Entries follow [docs/changelog-style.md](docs/changelog-style.md).

## 1.3.1 (unreleased)

## 1.3.0 (2026-12-23)

This version adds text, selection, a ruler and an export dialog, and has a new interface on the Mac.

### Upgrade notes

- Updates: Version 1.2.0 installs this version through its update dialog. Later updates are installed through the new update window.
- iPad: The iPad app asks once more to install the version from the Mac. After that it installs new versions through TrollStore without asking.
- Sync: As in version 1.2.0, ink written on an offline iPad is lost if the Mac switches to another board before the iPad reconnects.

### Added

- Text: The Text tool types text on any board. A click places a caret and the text grows to the right; a diagonal drag makes a box whose text wraps.
- Text: A selected text box can be moved, resized, deleted and given another size, color or bold. A double click edits its text.
- Text: A new text box takes its size from nearby text, the body text of a PDF page or nearby handwriting, and is white on dark pages.
- Text: Text syncs to every device while typing. A box is edited on one device at a time, and each change is undone in one step.
- Text: When a box is also changed or deleted elsewhere while a device is offline, only one of the changes is kept after reconnecting.
- Text: Exported PDFs contain the text as real text that can be selected and searched. Color emoji are blank in exported files.
- Text: On the iPad, Apple Pencil writing inside an open text box is turned into text by Scribble.
- Text: The Text tool can be turned off for each device. Existing text is still shown, synced and exported.
- Ink: Drawing a loop with the lasso selects ink and text. A selection is moved, scaled, cut, copied, duplicated or deleted, and can be pasted on another board.
- Ink: On the iPad, a finger drags a selection and two fingers pinch inside it to scale it.
- Mac: The select tool selects ink or text with a click, outlines what is under the pointer, and adds or removes items with Shift-click.
- Ink: With Shape recognition on, a stroke becomes a straight line when the Pencil stays still for 0.5 s at its end. It is off by default and set for each device.
- iPad: The Ruler button in the tool picker shows a ruler that two fingers move and rotate. A Pencil stroke started near its edge is drawn as a straight line.
- Export: The export dialog exports all pages, the current page, typed page numbers such as `1-5, 8` or selected pages as a PDF, a PNG file or a ZIP of PNG files.
- Export: Boards are divided into pages automatically. Page frames can be moved, resized, added and deleted on the board before exporting.
- Export: The paper follows the content by default. A4, A3 and Letter are available, and PNG pages are exported at 150, 300 or 600 dpi.
- Export: The whole board can be exported without pagination as one PDF page or one PNG image.
- Export: PDF pages of infinite and note boards contain vector ink, which stays sharp at any zoom.
- Export: The export dialog saves the board file (`.wbz`). Opening it in the app creates a board with the same content.
- Library: The Library replaces the board picker. A sidebar lists Recent, All Boards, folders, apps and the Trash, and boards are shown as a grid or a list.
- Library: Several boards are selected with Command-click and moved or trashed together, also by dragging them onto the sidebar.
- Library: A board can be duplicated together with its ink, background, folder and original file.
- Library: Several PDF and image files can be dropped at once. A file dropped on a folder in the sidebar is imported into that folder.
- Documents: Importing a PDF of more than one page opens a dialog that imports all pages, a range or selected pages, with a blank page after each one if wanted.
- Documents: Blank pages are inserted before or after a page from its menu: right-click on the Mac, hold a finger on touch devices.
- Documents: A page scrubber on the right edge of a document board turns to any page. It can be turned off for each device.
- Mac: The Connect other devices panel shows a QR code of the board address and the connected devices. A message appears when a device connects or disconnects.
- Mac: V, P, M, H, E and T choose select, pen, marker, highlighter, eraser and text.
- Mac: The zoom control shows the zoom percentage. Clicking it opens a menu with zoom in, zoom out, actual size and back to content.
- Sync: The connection panels list the other devices that have the board open. Go jumps to the area that a device shows.
- Settings: `update_channel` in the configuration file selects `alpha` test builds or `stable` releases.
- inksync: Version 0.4.0 adds the interfaces below.
- inksync: Hubs emit an `attached` event when a connection is registered after its handshake.
- inksync: `Hub.replace_board` replaces a board's metadata and strokes, and connections on the board reopen it with a new epoch.
- inksync: A `sheet` layer without `src` is drawn as a blank page with the board's background pattern.
- inksync: Pads emit a `view` event when the view moves or zooms.
- inksync: An `update` operation replaces existing strokes with new full strokes, keeping their order. Pads add `updateStrokes`, `insertStrokes` and `deleteStrokes`, each undone in one step.
- inksync: `InputController.setClaim` handlers can take a second finger with `second` and `lift`, and `selection.js` computes the outline of selected strokes.

### Changed

- Mac: A top bar holds the Library and the board name on the left, the tools in the middle, and zoom, devices, export and board settings on the right.
- Mac: Colors, widths and text options are in a strip under the tools. Each pen keeps its own color and width.
- Mac: The interface uses the system font, solid panels and redrawn icons. Resting the pointer on a button shows its name and shortcut.
- Mac: Clear Board and the switches of the More menu are in Board settings.
- Mac: Command-0 shows the board at actual size, as in the zoom menu, instead of fitting it to the window.
- Mac: The menu bar is in Chinese, and About is the standard macOS window with the full version and links to the changelog and the log file.
- Boards: Deleting a board moves it to the Trash, where it can be restored. Boards in the Trash for more than 30 days are deleted permanently.
- Updates: The Mac app updates with Sparkle and downloads only the changed parts of the app when updating from one of the three previous versions.
- iPad: Dragging and pinch zoom are smoother on boards with much ink.
- iPad: The Library button is at the top left, and the color of the connection button at the top right shows the connection state.
- iPad: The connection panel shows the version of the iPad app on the Mac, with a button that installs it through TrollStore.
- Sync: While the Mac is unreachable, open boards stay writable, show that the Mac was not found within about 10 s, and reconnect automatically when it is back.
- Documents: Ink is written only on the pages. A stroke cannot start between pages or outside them, and ink running past a page edge is hidden, as in export.
- Export: Exporting a document board with many strokes takes about one third of the previous time.
- Library: Settings in the sidebar shows the connection, the permissions for other devices and the storage location.
- Interface: Menus, panels and dialogs grow from the button that opened them. With Reduce motion turned on, they appear and disappear at once.
- Interface: Labels and messages use consistent wording. Error messages are short, and the details are written to the log file.
- Sketch: The sketch page shows the connection state as text, and its copy button is named Copy as image.
- inksync: On a board with sheet layers, strokes start only on a sheet and ink is drawn only on the sheets.

### Fixed

- iPad: The app stayed on a loading screen or an error page when the Mac was off, asleep or on another network.
- iPad: The board could not leave the search for another Mac when no Mac was found.
- Sync: A device stayed offline for minutes after the Mac woke from sleep.
- Sync: A page that was loading when the Mac became unreachable stayed blank.
- Sync: An iPad that fell asleep could disconnect the other devices for up to 30 s.
- Documents: Pages opened while the Mac was unreachable had no background after reconnecting.
- Boards: Creating or opening a board while the Mac was unreachable had no effect and showed no message.
- iPad: Writing with the Pencil in the iPad app brought up the Scribble palette in the bottom-left corner.
- iPad: In Safari in Split View or Stage Manager, ink could land far from the Pencil after the window was resized.
- iPad: Spreading two fingers sometimes zoomed out, and dragging one finger sometimes zoomed.
- Tool picker: A panel such as the ink size could not be closed by tapping the board.
- iPad: Nothing happened after tapping Update in the iPad app when TrollStore could not be opened.
- Documents: A PDF of more than about 115 pages, such as a textbook, could not be imported.
- Documents: The pages of a PDF after the 400th were left out without a message. The pages to import are now chosen in the import dialog.
- Export: The PNG of a widely spread board was blurred, because its long edge was limited to 4096 px.
- Export: In exported PDF files, curves were pulled inward and sharp turns at the end of a stroke were cut short.
- Interface: Messages shown at the same time covered each other.

## 1.2.0 (2026-10-22)

### Upgrade notes

- Settings: To open the board under an address other than an IP address, `*.local`, `localhost` or the Mac host name, add the address to `allowed_hosts` in the configuration file.

### Added

- Sketch: Write on the iPad with Apple Pencil and copy the result on the Mac as a PNG with a transparent background. See docs/sketch.md.
- Sketch: A sketch is kept in memory only. Closing it discards the sketch and returns the iPad to the previous board.
- Sketch: Without the extension, the sketch is available at `http://127.0.0.1:8848/sketch` in any browser.
- Extension: An Edge and Chrome extension opens the sketch from the toolbar or with Alt+Shift+S. It is published with each release.
- inksync: Version 0.3.0 adds transient boards, a connection-closed event and PNG export with a transparent background.

### Changed

- Eraser: The pixel eraser width follows the Pencil angle during a stroke, as it did before 0.9.32.

### Fixed

- Tool picker: An area above the tool picker did not accept ink after a panel or the More menu had been opened and closed. Present since 0.9.26.
- Tool picker: Writing in that area could change hidden settings, such as switching the eraser from Object to Pixel mode.
- Export: Pixel-eraser masks on the second and later pages of a PDF appeared inverted. Present since 0.9.27.
- Sketch: Copying a sketch with ink spread over a large area produced an empty image.

### Security

- Sync: Web pages open in a browser on the Mac could connect to the board server and read, change or delete boards. The server now rejects requests from other origins.
- inksync: `mount` applies the same check by default and accepts the `allowed_origins` and `allowed_hosts` arguments. `guard_middleware` is added.

## 1.1.0 (2026-10-01)

The inksync sync component is redesigned so that other projects can use the handwriting pad on their own servers. The board app is used as before.

### Upgrade notes

- Storage: The first start converts the storage directory, creating `index.sqlite` and `space.json` and renaming `index.json` to `index.v1.json`.
- Storage: The data before conversion is backed up to `backups/upgrade/`. If the backup fails, the app does not start and shows the reason.
- Storage: Downgrading is not supported. To return to 1.0.x, restore the storage directory from `backups/upgrade/`.
- Boards: Boards created by apps in 1.0.x move into the space of each app (`spaces/<app name>/`) and no longer appear in the board list.
- iPad: The iPad shell does not need an update. Open 1.0.x pages continue to work and load the new version after a reload.
- inksync: Version 0.2.0 is not compatible with 0.1. Pages that embed the pad must be updated as described in docs/embed.md.

### Added

- Boards: The number of boards is not limited. The board list is served from a SQLite index, and start-up takes about 0.5 s with 20,000 boards.
- Boards: The board chooser lists each installed app. Its boards can be browsed page by page and viewed read-only with the Manage boards permission.
- Embedding: Embedded pads support infinite, fixed-width and fixed-size canvases, several image layers, app data and switching boards with `open`.
- inksync: Access rules are defined by the host through `Policy`, so boards can be separated per user. `examples/qb-server` is a complete example.
- inksync: The pad front end is distributed with inksync and served by `serve_sdk` at `/inksync/inkpad.js`. See packages/inksync/README.md.

### Changed

- Sync: Boards are saved and loaded on a background thread, so saving a large board does not delay sync. Boards not used for a while are released from memory.
- Storage: Browser caches are kept per project, with at most 200 boards each.
- Updates: After the server is upgraded, open pages reload when idle.

## 1.0.1 (2026-09-30)

### Added

- Mac: PDF and image files list the app under Open With in Finder, and `.wbz` files open with a double-click.
- Mac: A `.wbz` file from outside the storage directory, such as a backup, is imported as a new board.
- Boards: The name field of a new folder is selected for editing, as in Finder.
- Embedding: Other web apps can embed a pad that syncs with the Mac, with one board per page element and an optional underlay image. See docs/embed.md.
- Embedding: Apps are installed in `apps/` in the storage directory.
- Embedding: The embedded pad can run without a server (`transport: "local"`), sync to another address, or use a custom transport.
- Settings: Board settings on the Mac select the app that the iPad opens (iPad home app).
- iPad: The iPad shell connects to other services by name through the Source setting `@name` or `whiteboard-shell://open?source=name`. The shell must be reinstalled.
- inksync: The sync server is a separate package, `inksync` (`packages/inksync`), that mounts on any aiohttp application.
- inksync: Services register with `inksync.netinfo.advertise`.

### Changed

- Storage: Input recordings are limited to the newest 50 files and 256 MB in total.

### Fixed

- Settings: Permission changes on the Mac did not apply to connected devices until they reloaded.
- Boards: A PDF or image dropped onto the window while a folder was open in the board chooser was not placed in that folder.
- Export: Image export of a document board kept ink erased with the pixel eraser and rounded the ends of split strokes.

### Security

- Sync: Devices without the Manage boards permission received the full board list and the document pages of other boards.
- Sync: Requests forwarded by a proxy were treated as requests from the Mac. The Mac is now recognized on every network interface and on IPv6.
- inksync: Permissions are granted only to the local machine by default. Devices with write access can create boards only for installed apps, up to 5,000 per app.

## 1.0.0 (2026-09-29)

The first stable release. It adds no features and concentrates on data safety, connection stability and consistent behavior.

### Changed

- Storage: A board file that cannot be read completely opens read-only with an explanation, and the original file is not overwritten.
- Storage: On the Mac, Edit anyway unlocks such a board after copying the original file to `backups/locked/` in the storage directory.
- Storage: The first start after an upgrade or downgrade copies all boards to `backups/upgrade/`. The latest five backups are kept.
- Settings: The configuration file is written to a temporary file and then replaced. An unreadable configuration file is renamed and kept instead of being reset.
- Tool picker: The tool picker is used on the iPad only. The Mac window, desktop browsers and other touch devices use the classic toolbar.
- Boards: While a board is read-only, drawing pans the canvas, and clearing the board and changing the background are unavailable.
- Updates: A device running a prerelease is offered the release with the same version number.

### Fixed

- Storage: A board that failed to save during autosave prevented the remaining boards from being saved.
- Documents: Importing a PDF or image could modify board data at the same time as autosave.
- Documents: Importing a PDF or showing a document page failed intermittently with the error "Set changed size during iteration".
- Sync: A malformed message closed the connection, and the client could disconnect and reconnect repeatedly.
- Settings: A port chosen because the configured port was busy was saved, which invalidated the address stored on the iPad.
- Settings: The `--port` and `--data-dir` command-line options were saved. They now apply to the current run only.
- Settings: If a newly chosen storage directory could not be used, the server remained stopped.
- iPad: The search field, the board name field and the folder name fields in the board chooser did not accept text.
- Boards: In a text field, ⌘Z, ⌘Y, ⌘+, ⌘- and ⌘0 undid strokes or zoomed the board, and a space started panning the canvas.
- Boards: Pressing Return to choose an input method candidate in a folder name field submitted the unfinished name.
- Updates: The iPad shell prompted repeatedly for an update when the Mac ran a prerelease.
- Mac: Log lines were written twice in the packaged app.

### Removed

- Settings: The option to switch between the tool picker and the classic toolbar has been removed.
- Mac: The page for tuning drag behavior is no longer included in the app.
