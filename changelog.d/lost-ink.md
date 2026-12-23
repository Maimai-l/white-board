### Changed

- inksync: Added the policy method `can_deliver_late`, which decides whether late ink for a board the device can no longer open is accepted. The default is no.

### Fixed

- Text: Changes made offline were lost if another device deleted the text box in the meantime. The box stays with those changes.
- Text: An offline edit overwrote text that another device wrote later in the same box. Both edits are merged in the box, and the text from both sides is kept.
- Sync: An edit could be applied twice after a lost connection, which restored deleted items or cleared later ink. Each edit takes effect once, also after a restart of the Mac app.
- Sync: If a board was deleted and a new one was created with the same ID, offline ink from the old board appeared on the new one. It is kept on the device.
- Text: Offline edits were refused if the text from both devices exceeded 20,000 characters. All of it is kept; the limit applies only to typing.
- Sync: Deleting many long text boxes at once broke the connection repeatedly, and the boxes were not deleted.
- Sync: Ink written while a board was still loading could end up different on other devices.
- Sync: Undoing a clear of more than 2000 strokes restored only 2000 of them on the Mac and other devices. Moving, pasting and deleting many strokes had the same limit.
- Sync: A stroke in progress on one device moved to the new board when another device changed boards. The stroke, erasing and text being typed stay on their board.
- Sync: Ink written on an iPad without permission to manage boards was lost if the Mac changed boards before the ink arrived. It is delivered to its own board.
- Sync: Ink that the Mac refused disappeared without a message. It is kept on the device, a message explains why, and it is sent again later.
