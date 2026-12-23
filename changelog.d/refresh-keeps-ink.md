### Changed

- inksync: `open()` waits for a stroke in progress before it changes boards. A call replaced by a later one is rejected with `superseded`.

### Fixed

- Sync: Ink written offline was lost if the page was reloaded, closed or crashed within a few seconds. Each stroke is stored on the device as soon as it is finished.
- Sync: With the same board open in two tabs of one browser, the first tab stopped receiving changes but still showed as connected.
- Documents: Undo after inserting or deleting a page could put ink back in the wrong place. The undo history is cleared when pages move.
- inksync: A stroke started while the next board was loading ended up on that board. It stays on the board where it was started.
- Sync: A malformed character in the data a device sent, such as in a board name, could stop the board from being saved, and its content was lost after a restart.
- Sync: If a board's file was replaced by an older copy, ink that a device had not yet seen confirmed could be lost. The device sends it again.
- Library: Viewing an app's board on a device that still held unsent ink for it deleted that ink. A read-only view leaves it alone, and it is sent when the app is opened.
