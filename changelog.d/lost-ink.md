### Changed

- inksync: Added the policy method `can_deliver_late`, which decides whether late ink for a board the device can no longer open is accepted. The default is no.

### Fixed

- Text: Text written offline was lost if another device deleted the box in the meantime. The box stays with the text written offline.
- Text: An offline edit overwrote text that another device wrote later in the same box. Both are kept, the offline text in a new box below.
- Sync: A new text box or a cleared board could be applied twice after a lost connection, which restored deleted boxes or cleared later ink.
- Sync: Undoing a clear of more than 2000 strokes restored only 2000 of them on the Mac and other devices. Moving, pasting and deleting many strokes had the same limit.
- Sync: A stroke in progress on one device moved to the new board when another device changed boards. The stroke, erasing and text being typed stay on their board.
- Sync: Ink written on an iPad without permission to manage boards was lost if the Mac changed boards before the ink arrived. It is delivered to its own board.
- Sync: Ink that the Mac refused disappeared without a message. It is kept on the device, a message explains why, and it is sent again later.
