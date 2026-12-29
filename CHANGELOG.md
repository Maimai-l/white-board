# Changelog

This file lists the notable changes to the board app and to inksync. The section of a version is used as its GitHub release notes and is shown in the in-app update dialog. Entries follow [docs/changelog-style.md](docs/changelog-style.md).

## 1.3.10 (2026-12-29)

A paired iPad can now export while the Mac is away, and strokes keep their width to the end.

### Upgrade notes

- iPad: Update the iPad app as well. Exporting without the Mac needs the app of this version.

### Added

- iPad: A paired iPad exports boards as PDF, PNG or board files while the Mac is away. Ink on a PDF is added to the original, whose text, links and form fields remain.

### Fixed

- Ink: Lifting the pen no longer thins the end of a stroke or leaves a gap or a small ball there. Ink written earlier is drawn the same way.
- Ink: A short drop in pressure in the middle of a stroke no longer pinches it.
- iPad: The Update button in Settings no longer blinks while the iPad syncs with the Mac.
- Export: Where two quick erasing movements crossed, erased ink reappeared in the exported file.

## 1.3.9 (2026-12-28)

An iPad can be paired with a Mac and then keeps every board, also without the Mac.

### Upgrade notes

- iPad: Update the iPad app as well. Pairing needs the app of this version.

### Added

- iPad: The iPad app can be paired with a Mac by scanning a code. It then keeps every board, which can be opened and written on without the Mac, and syncs when the Mac is back.
- iPad: On a paired iPad, boards can be created, renamed and deleted, and PDFs and pictures imported, without the Mac.
- Settings: Paired devices are listed on the Mac, where they can be renamed and removed.
- Sync: A switch in the connection panel lets the iPad and the Mac show different boards. It is on by default, which keeps them on the same board as before.

### Changed

- Settings: The QR code moved from the library's settings to a panel that opens from there and from the connection button.
- Settings: The switches for what other devices may do are now called browser access permissions. They do not limit a paired iPad, which can do everything the Mac window can.

### Fixed

- Ink: While the board was dragged on one device, a stroke written on another device could appear a few pixels off until the board was redrawn.
- Export: On macOS 15 and later, text in exported PDFs and pictures used another font than the board, with different letter widths.
- Text: On macOS 15 and later, small text could break into other lines while it was typed than after it was placed.
- Text: On the Mac, text typed close to the edge of a page could end up with one character on each line.

## 1.3.8 (2026-12-27)

The iPad app opens and can be written on without the Mac, and PDF boards stay sharp.

### Upgrade notes

- iPad: Update the iPad app as well. Writing without the Mac needs the app of this version.

### Added

- iPad: The iPad app opens without the Mac. The last board and any other board opened on this iPad can be written on, and the changes are sent when the Mac is back.
- iPad: Without the Mac, boards that were never opened on this iPad are dimmed in the library.
- iPad: Every page of a PDF board opened on this iPad is sharp without the Mac, including pages that were not looked at before.

### Changed

- iPad: Ink that the Mac has not received is also stored in a file in the iPad app, so it is kept when iPadOS clears web data.
- iPad: The first launch after this update moves the stored boards and unsent ink to the new version of the app. The Mac is not needed for this.

### Fixed

- Documents: HEIC photos from an iPhone could not be imported as a new board on the Mac.

## 1.3.7 (2026-12-26)

Ink is no longer lost when the Mac loses power or its disk is full, and photos are imported upright.

### Upgrade notes

- Documents: Photos that an earlier version imported on their side stay that way. Import them again to turn them upright.

### Added

- Storage: When boards cannot be saved, for example because the disk is full, the Mac and every connected iPad show a message until they are saved.
- Mac: Quitting while something could not be saved asks first.

### Fixed

- Sync: Strokes written on the iPad in the last few seconds before the Mac lost power or the app crashed were lost.
- Ink: A stroke disappeared when the page did not notice the pen being lifted and the next stroke began.
- Sync: Half a stroke stayed on the other screens when a device lost its connection while writing.
- Sync: Content that the Mac refused disappeared from the screen without a message.
- Documents: Photos taken upright with a phone were imported lying on their side.
- Documents: Imported iPhone photos looked paler than the originals.
- Documents: Transparent parts of imported PNG pictures were black.
- Ink: Circling only a small, slowly written part of a stroke with the lasso selected the whole stroke.
- Library: A new name was lost when a board was renamed at the moment it was being opened.
- Interface: Clicking the library or settings button did nothing when it could not be opened, with no message.

## 1.3.6 (2026-12-25)

Pictures can be placed on a page, written on, grouped and locked. Shape recognition covers more shapes.

### Upgrade notes

- Boards: Version 1.3.5 and earlier open a board with pictures read-only. If it is edited there anyway, its groups and locks are lost.
- Text: Version 1.3.3 and earlier show text on answer lines with their own line spacing, and discard the spacing when they save the board. The text itself is kept.

### Added

- Boards: Pictures can be placed on a page and written on. On the Mac, paste them with Command-V or drop them on the page. On the iPad, touch and hold the page.
- Boards: Placed pictures can be moved, scaled, cropped and rotated. They align with the middle of the page, its margins and other pictures.
- Boards: Ink written on a picture forms a group with it. The ink moves, scales, turns and is deleted together with the picture.
- Boards: Pictures, ink and text boxes can be grouped and ungrouped. On the Mac, press Command-G and Shift-Command-G.
- Boards: Pictures and groups can be locked. Locked content cannot be selected or erased. To unlock it, right-click it on the Mac, or touch and hold it on the iPad.
- Text: Text typed on the answer lines of a PDF sits on the lines. Return or a full line continues on the next line. Lines of tables and lines on scanned pages are not recognized.
- Ink: Shape recognition also turns a stroke that ends with a pause into a clean arrow, circle, ellipse, rectangle, triangle or quadrilateral.
- Ink: A V, two barbs or a small triangle drawn at the end of a straightened line turns it into an arrow as soon as the pen lifts.
- Ink: Before the pen lifts, moving it resizes a recognized shape or moves the end of a line or arrow.

### Changed

- Text: Every ruled answer line is a separate field on an iPad while it is being edited, so handwriting lands on the line it was written on. The answer is still stored as one text box.
- Mac: Dropping a picture on an open board places it on the page. With the library open, it still creates a new board.
- iPad: The menu that opens after touching and holding the page has icons and no longer opens under the finger.
- Ink: Selected ink has a solid blue frame, and each selected stroke is traced in light blue. Ink inside the frame that is not selected has no tracing. The iPad and the Mac look the same.
- Ink: Dragging anywhere inside the frame moves the selection, including the empty areas between the strokes.
- iPad: The dark strip for selected ink is a light bar with icons and names: Cut, Copy, Duplicate, Delete and More. It is below the selection, or above or inside it when there is no room.
- iPad: The Paste button that appears on empty paper is light instead of dark.
- Ink: Shape recognition straightens a line even when the pen hooks back slightly at either end.
- Ink: Shape recognition sets nearly horizontal and vertical lines upright and draws them with an even width.
- Library: New Board lists the same three items on the iPad and the Mac, in the same order and with the same icons: board, note, and import of a PDF or an image.
- Library: Board cards no longer show an icon for the kind of board. VoiceOver reads the kind, and the list on the Mac still has a column for it.
- Interface: The iPad and the Mac draw the same icon for the same function. Several icons on the iPad and on other tablets have slightly different outlines.

### Fixed

- Mac: The buttons beside the address and the connected devices were slightly out of line with each other.
- Ink: After the pixel eraser passed over a text box, ink moved under that text box appeared partly erased.
- Boards: Content from a later version is no longer shown as a line or lost when a read-only board is edited anyway. It stays hidden and is kept in the file.
- Mac: After copying the address, the button could fail to say so, or change back at once, when a device connected.
- Text: Editing a saved answer on an iPad starts on the tapped line instead of the last one.
- Text: Dragging selected words out of place no longer deletes them.
- Text: A long text without line breaks stopped the page for up to several seconds each time it was laid out, for example after typing, resizing or opening the board.
- Boards: Handwriting or a text box that was being dragged while another device inserted or deleted a page above it moved to a different page. It now stays on its own page.
- Boards: Dragging the page slowly while it was still being drawn could send it gliding far away on release.
- Mac: A panel opened right after choosing a tool appeared too close to the tool options.
- Ink: Where strokes cross, the later one stays on top after you erase a stroke or scroll the board.
- Library: On iPad, the menu that opens after touching and holding a board started about 14 points to the left of its intended position.
- Library: On iPad, a menu item with an open submenu was not highlighted.
- Library: On the Mac, a submenu opened right after its menu appeared a few points away from its item.
- Mac: Panels, the export, import, confirmation and feedback dialogs, and a Library that had just been opened disappeared at once instead of fading out when closed.
- Library: On the iPad, the sidebar covered the whole Library after the app changed from full screen to a narrow split view, and the boards were not visible.
- Documents: In the import dialog, pressing Return with the keyboard focus on Cancel, Deselect All or a page imported the document.
- Documents: Moving through the page field of the import dialog with Tab cleared the selected pages.
- Mac: Pressing Tab in a dialog could move the keyboard focus to the controls behind it.
- Boards: Edit anyway was offered for a board whose file was missing or could not be opened, and choosing it had no effect.
- Sync: When both strokes and a clear made offline were refused after the Mac had changed boards, the message that the original board was not cleared did not appear.
- Export: Exporting a PDF board works again when the app is started from source, where it had failed since November.
- Export: A stroke that crossed the end of a page, such as a long margin line or a brace, lost everything below that page.
- Export: Beside a line that runs over several pages, a page could be cut through the writing instead of between two lines.

## 1.3.5 (2026-12-25)

This version restores the smooth ink of 1.3.2 for the pen and the marker.

### Upgrade notes

- Ink: Existing boards are shown and exported with the restored pen and marker. The saved strokes are not changed.

### Fixed

- Ink: Letters and tick marks written quickly in Safari on the iPad consisted of straight pieces instead of curves (since 1.3.3).
- Ink: The outer side of tight bends was thinner than the rest of the stroke (1.3.2 and earlier).
- Ink: A light, short stroke of only two points was drawn at full width (1.3.2 and earlier).
- Ink: Very fast back-and-forth strokes could twist and break at the turns (1.3.2 and earlier).
- Eraser: Tapping the ink of a quickly written curve could fail to erase it (1.3.2 and earlier).

## 1.3.4 (2026-12-25)

This version restores the device, permission and storage settings of the Mac app and fixes the editing of saved text on iPadOS 15.

### Fixed

- Mac: The app window could lack the button for connecting other devices, and its settings could lack the QR code, the permissions and the storage location.
- Library: In the settings, the list of other devices touched the edges of its card.
- Text: On iPadOS 15, text that had been saved could be opened again but not edited: typing had no effect.

## 1.3.3 (2026-12-25)

This version draws the pens and the highlighter anew, adds a way to submit feedback, and fixes the loss of ink when board files are replaced or PDF files are damaged.

### Upgrade notes

- Ink: Existing boards are shown and exported with the new pens and the new highlighter. The saved strokes are not changed.
- inksync: An operation that contains an invalid stroke is now rejected as a whole, and coordinates above 10^15 are rejected.

### Added

- Feedback: A report can be submitted from the Help menu, from Settings in the library and from More on the iPad. A screenshot and the log of the last 30 minutes are attached by default.
- Feedback: A report that cannot be sent is stored, and is sent when the network, the GitHub login or the connection to the Mac returns.
- Feedback: Settings in the library lists the reports that have not been sent.
- Feedback: Copy Recent Log copies the log of the last 30 minutes to the clipboard, on the Mac and on the iPad.
- inksync: `Hub.on` accepts the event `kept`, which reports a version changed by another program that was stored as a new board.

### Changed

- Ink: The highlighter now has a flat, upright nib. Horizontal lines are wide, vertical ones thin, and going over a place again makes it darker.
- Ink: The highlighter no longer fades the writing under it, on screen and in exported PDFs and images.
- Ink: Pen and marker strokes follow the pencil more closely. Existing boards are shown the new way too; the saved strokes are not changed.
- Text: On a PDF page, new text takes the size of the text next to the click instead of the most common size on the page. Scanned pages are unchanged.
- Text: Existing text that runs past the edge of the paper keeps its look, and wraps the next time it is edited.
- iPad: The back button, search, view, sort and New Board are in one row at the top of the library, with the title on the next row, aligned with the boards.
- iPad: View and sort in the library share one menu.
- iPad: In a narrow window, library search is an icon that opens a search field across the top row, and New Board shows only a plus sign.
- Interface: While a menu, a panel or the color panel is open, keys on a hardware keyboard no longer change the tool or edit the board behind it.
- Interface: Several messages use standard system wording, and a file that cannot be opened is reported the same way everywhere.
- Documents: Pages of a PDF are drawn in a separate process that uses about 40 MB of memory. It starts when first needed and exits after 10 minutes without use.
- Documents: Drawing a PDF page stops after 90 seconds, or after 5 minutes during an export. The page then stays empty and is tried again later, or the export fails.
- Storage: Renaming, filing or deleting a board whose file is missing has no effect. Previously the change was shown and was lost when the file returned.
- Storage: Renaming or deleting a folder leaves boards whose files are missing in the folder, and the folder stays in the list.
- inksync: An operation that contains an invalid stroke is rejected as a whole. Previously the invalid strokes were skipped without notice.
- inksync: Coordinates above 10^15 in operations are rejected. Existing files are not affected.
- inksync: `Hub.replace_board` accepts `moved`, which describes how the content moved, so that ink written offline follows it.

### Fixed

- Storage: A new name, folder or background was lost if the computer lost power within a few seconds.
- Storage: Quitting at the moment the application restarted for a new storage directory could skip the final steps of shutting down.
- Storage: Ink that was saved could be lost if an older file replaced the file of an open board. Erased strokes, names and backgrounds also went back. The newer content is now restored.
- Storage: If two computers had changed a board separately, one version could be lost when a sync service replaced the file. The version in memory is now stored as a separate board.
- Storage: Editing a read-only board just after its file had finished downloading showed an empty board.
- Storage: A board opened read-only because its file was missing or incomplete stayed read-only after the file returned. It now opens within seconds.
- Storage: A separate board made from a version changed elsewhere did not appear in the library until the next refresh.
- Storage: The application did not start if the storage directory contained a pipe with the name of a board.
- Sync: After an interface error, a stroke written on another device could be missing on this device even after the page was refreshed.
- Sync: After the name or background was changed offline, a device no longer received changes from others after it reconnected.
- Sync: Ink that was erased, restored and moved offline returned to its old place on that device after it reconnected.
- Sync: Ink written offline was not sent after an interface error, although the status was online.
- Sync: Ink that could not be accepted stayed visible on the device where it was written, but was missing on others.
- Sync: A stroke with extremely large coordinates made the page stop responding.
- Sync: A device that reconnected kept showing old content if the board file had been replaced in the meantime.
- Documents: Ink written offline appeared on another page if a page had been inserted or deleted in the meantime.
- Documents: Certain damaged PDF files made the application quit during import, and strokes from the last few seconds were lost.
- Documents: A PDF page that could not be drawn made the application quit each time the page was displayed.
- Documents: A PDF page that took very long to draw blocked the pages of all other PDFs and kept the application from quitting.
- Text: Text typed after a click ran past the right edge of PDF pages, pictures, blank pages and notes. It now wraps at the edge of the printed text or of the paper.
- Ink: Sharp turns no longer look as if they had a bump beside them.
- Ink: Thick marker strokes no longer end short of where the pen was lifted.
- Ink: A pen stroke written on iPad could suddenly become thicker near its end.
- Ink: A wavy line drawn on purpose, such as an underline, is no longer turned into a straight line when the pen pauses at its end.
- Mac: The top of the first page was hidden behind the top bar after a PDF was imported or a board was opened for the first time.
- Mac: Back to content, the page scrubber and jumping to another device left the top of the page behind the top bar.
- iPad: On iPadOS 15, menus were taller than intended and buttons were 2 points out of position.
- iPad: On iPadOS 15, the search field in the library showed two magnifying glasses.
- Tool picker: A tool chosen with a hardware keyboard or by editing a text box from its menu was not shown on the iPad, and the previous tool could not be selected again.
- Tool picker: The color and width chosen for a pen were lost after the page reloaded, except for the pen in use.
- Tool picker: The width and color panels of a pen stayed open after another tool was chosen with the keyboard.
- Boards: On Mac, ⌘⌫ and Return acted on the board selected behind the New Board panel.
- Boards: Return directly after opening the library pressed the button behind it instead of opening the selected board.
- Export: While adjusting the pages, shortcuts such as E and ⌘Z changed the board. Escape now returns to the export window.
- Interface: On iPad, shortcuts on a hardware keyboard changed the board behind an open export or import window, or an open tool picker panel.
- Interface: The first tap on the read-only message had no effect while a tool picker panel was open.
- Interface: The first tap on a menu item directly after a long press on a touch device had no effect.
- Interface: Escape closed two things at once when the read-only message appeared over an open panel or menu.
- Interface: Escape saved a half-typed board name in More on Android tablets instead of discarding it.
- Interface: The app showed no board when one part of the interface, such as the library or export, failed to load. The board now opens, and a message names the missing part.

## 1.3.2 (2026-12-24)

### Fixed

- iPad: On iPadOS 15, the icons in the More menu of the tool picker filled the menu and covered the board name, Export and Insert Page.

## 1.3.1 (2026-12-24)

This version fixes the loss of ink and text on devices that are offline or refreshed, and errors in backups and exported PDF files.

### Upgrade notes

- Storage: The backup made at the first start now includes the original PDF and image files. On exFAT disks it takes as much space as those files.
- Text: Version 1.3.0 opens a board read-only if one of its text boxes exceeds 20,000 characters. This can occur after edits from several devices are merged.

### Added

- iPad: More in the tool picker renames, exports and clears the board, and sets its background; the classic toolbar on other touch devices has the same More.

### Changed

- Storage: Backups made before an update are kept by date: the latest 5, and the first one of each of the last 7 days and 8 weeks with a backup.
- Storage: On exFAT disks, where every backup is a full copy, the latest 5 and the first one of each of the last 3 weeks are kept.
- Storage: When the disk has no room for a backup, the oldest backups are deleted first. The latest two complete ones are always kept.
- Storage: If there is still no room for a backup, the app starts without it and displays a message with the space needed.
- Storage: A storage directory can be open in only one process at a time. A second instance does not start and reports the reason.
- Documents: Turning the pages of a PDF no longer repaints the whole screen while the finger is moving.
- Documents: After a fast flip, the page on screen loads its sharp image before the pages that were passed.
- Documents: Jumping with the page scrubber shows a low-resolution image of the page until the sharp image is ready.
- Mac: The waiting and error pages follow the dark appearance.
- iPad: One bar at the top left holds the back button, the board name and the connection icon. The buttons at the top right are removed.
- iPad: The panel of the connection icon lists the page that the Mac and the other devices are on, and offers a retry while the Mac is not connected.
- iPad: The background moves from Board settings to More, and Export moves there from the top right.
- iPad: New Folder is the last row of the folder list in the Library sidebar, instead of a plus button next to the Folders heading. The heading is hidden while there are no folders.
- iPad: In a narrow Split View, the library, the export and import dialogs, and the toolbar fit the window.
- Tool picker: The tool picker docks 20 points from every edge and floats above the bar at the top left, instead of below the top row.
- Tool picker: The collapsed tool picker opens when the pointer is over the circle, not near it.
- Library: Folders and boards sorted by name put numbers in order of size, so Chapter 2 comes before Chapter 10.
- Interface: Messages use the standard wording of system applications, for example when a board cannot be opened or a folder name is already in use.
- Interface: At most three messages show at once. A new one replaces the oldest, but never an error or an import still running.
- Interface: Several devices leaving or joining within a short time are announced in one message.
- inksync: Added the policy method `can_deliver_late`, which decides whether late ink for a board the device can no longer open is accepted. The default is no.
- inksync: `open()` waits for a stroke in progress before it changes boards. A call replaced by a later one is rejected with `superseded`.
- inksync: `FileStorage` locks its directory, raises `inksync.dirlock.StorageBusyError` when another process holds it, and accepts `convert_copy` and `lock_wait`.
- inksync: A board whose file was missing at startup still exists for `Hub.exists` and opens read-only, but is not listed. `create` does not replace it.

### Fixed

- Sync: Ink written offline was lost if the page was reloaded, closed or crashed within a few seconds. Each stroke is stored on the device as soon as it is finished.
- Sync: An edit could be applied twice after a lost connection, which restored deleted items or cleared later ink. Each edit takes effect once, also after a restart of the Mac app.
- Sync: If a board was deleted and a new one was created with the same ID, offline ink from the old board appeared on the new one. It is kept on the device.
- Sync: Deleting many long text boxes at once broke the connection repeatedly, and the boxes were not deleted.
- Sync: Ink written while a board was still loading could end up different on other devices.
- Sync: Undoing a clear of more than 2000 strokes restored only 2000 of them on the Mac and other devices. Moving, pasting and deleting many strokes had the same limit.
- Sync: A stroke in progress on one device moved to the new board when another device changed boards. The stroke, erasing and text being typed stay on their board.
- Sync: Ink written on an iPad without permission to manage boards was lost if the Mac changed boards before the ink arrived. It is delivered to its own board.
- Sync: Ink that the Mac refused disappeared without a message. It is kept on the device, a message explains why, and it is sent again later.
- Sync: With the same board open in two tabs of one browser, the first tab stopped receiving changes but still showed as connected.
- Sync: A malformed character in the data a device sent, such as in a board name, could stop the board from being saved, and its content was lost after a restart.
- Sync: If a board's file was replaced by an older copy, ink that a device had not yet seen confirmed could be lost. The device sends it again.
- Text: Color emoji in text boxes were blank in exported PDF and PNG files, and could not be found or copied in the PDF.
- Text: Bold text after or next to an emoji lost its bold style, or a different part of the text became bold, after the board was reopened, on other devices and in the exported PDF or PNG.
- Text: Changes made offline were lost if another device deleted the text box in the meantime. The box stays with those changes.
- Text: An offline edit overwrote text that another device wrote later in the same box. Both edits are merged in the box, and the text from both sides is kept.
- Text: Offline edits were refused if the text from both devices exceeded 20,000 characters. All of it is kept; the limit applies only to typing.
- Storage: Backups made before an update did not contain the original PDF and image files, so document boards could not be restored from them.
- Storage: One board file that could not be read kept all boards from being backed up. The other boards are backed up, and a message states how many are missing.
- Storage: After the app had opened another storage directory with a new version, the boards in the regular one were not backed up.
- Storage: The app did not start after an update when the backup of the boards took longer than 20 s.
- Storage: A board restored from the trash on another computer was still deleted permanently on this one after 30 days, or when the trash was emptied.
- Storage: A board whose file was away when it was opened could return to the trash after it had been restored, and was then deleted permanently.
- Storage: Choosing to edit anyway on a board whose file was missing started an empty board in its place. The board now stays read-only until its file returns.
- Storage: Renaming a board while it was being opened could bring back the old name.
- Storage: Files left in the storage directory by a write that was cut short are removed at the next start.
- Storage: The reason sent to every device for a board that could not be opened included the full path on the Mac.
- Storage: Two instances that used the same storage directory overwrote each other's ink.
- Storage: A board file changed by a sync service or a restored backup was overwritten at the next save. The other version is kept as a separate board.
- Storage: A board whose file was temporarily missing opened as an empty board that could be written on. It opens read-only.
- Storage: Renaming a board whose file could not be read at startup cleared its canvas size, folder and document pages.
- Storage: Empty folders, the board order and the current board were lost if `space.json` could not be read at startup or the conversion from 1.0.x was interrupted.
- Export: Lines in a text box that contains an emoji could wrap at a different position in the exported PDF or PNG than on the screen.
- Export: Images and fonts whose names in the original PDF were not stored as UTF-8, as in some older Chinese files, were missing or replaced in exported PDF files.
- Export: Long PDF documents with many links between their pages could not be exported as PDF.
- Export: Handwriting on a PDF whose page box is reversed, empty or larger than the page was missing from the exported PDF or appeared in the wrong place, without an error message.
- Export: Handwriting over a form field, text box, stamp or other annotation of the original PDF was covered by it in the exported PDF.
- Export: When only some pages of a PDF form were exported, the form fields and their values were not visible in some PDF readers.
- Export: PDF files with only some pages of a document could contain pages that were not selected, for example the target of a link. Readers did not show them, but their content could be extracted.
- Export: Form values that were filled in with an app such as macOS Preview were missing in exported PDF files.
- Export: Content that was deleted from a PDF in another app could appear again in the exported PDF file.
- Export: Hidden layers of a PDF became visible when only some of its pages were exported.
- Export: Text, images or note contents of some PDF files that were edited and saved several times were missing in exported PDF files.
- Export: Handwriting on some PDF pages was missing, hidden, smaller or in the wrong place in the exported PDF, because the original page left its drawing state unfinished.
- Export: If a PDF used one page object for several pages, the exported PDF showed the handwriting of the last of these pages on all of them.
- Documents: Values entered in the fields of a PDF form were not visible on the board or in exported PNG files.
- Documents: After an update that changes how PDF pages are drawn, devices continued to show the page images that they had stored before the update.
- Documents: A PDF that contained one page without a visible area could not be imported. The page now appears in full.
- Documents: Undo after inserting or deleting a page could put ink back in the wrong place. The undo history is cleared when pages move.
- Mac: Strokes could be lost when the storage directory was changed while boards could not be saved. The directory stays the same, and a message states the reason.
- Mac: The app took 8 s to quit when it was closed at the moment it finished starting.
- Mac: The sample text in the font size menu overlapped between rows at the larger sizes.
- Mac: The app closed without an explanation when the storage directory could not be opened or no port was free. A window states the reason.
- Mac: Files could not be opened from Finder after the storage directory had been changed.
- Mac: Files opened from Finder while the window was loading were placed outside the current folder, and a file that could not be opened was not reported.
- Mac: The last strokes could be lost when the app was quit while the storage directory was being changed.
- Mac: The app returned to the previous storage directory without a message when the selected one could not be used.
- Mac: The window buttons covered the toolbar after the storage directory had been changed.
- Mac: A long folder name wrapped onto several lines and extended past the toolbar.
- Mac: The address row in the Connect iPad panel was compressed when many devices were listed.
- iPad: The Library sidebar returned to the top of a long folder list whenever a folder was created, renamed or opened.
- iPad: With many devices connected, the connection panel covered the tool picker.
- iPad: The recording bar of the diagnostics could end up under the tool picker or the connection panel.
- iPad: The menu of the tool picker could open away from its button while the picker was still moving.
- iPad: On a small iPad held sideways, New Board in the library dropped to a second row while the sidebar was open.
- iPad: A long folder name widened the sidebar of the Library and left part of it visible after it was hidden.
- iPad: The list of folders in the menu that moves a board extended past the screen and could not be scrolled.
- iPad: The search field moved the New Board button to a second line in portrait orientation.
- iPad: A long message covered the board name in portrait orientation.
- iPad: The title of the export and import dialog was split over two lines when the file name was long, and the page list could be scrolled sideways.
- Library: Viewing an app's board on a device that still held unsent ink for it deleted that ink. A read-only view leaves it alone, and it is sent when the app is opened.
- Library: The hint for dropping a file was printed over the names of the boards.
- Settings: A long application name in the home page setting covered the label of the setting.
- Interface: A long file name without spaces extended past the edge of its message.
- Interface: On tablets, the connection panel covered the toolbar when many devices were listed.
- inksync: A stroke started while the next board was loading ended up on that board. It stays on the board where it was started.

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
