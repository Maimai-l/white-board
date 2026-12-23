### Changed

- inksync: `open()` waits for a stroke in progress before it changes boards. A call replaced by a later one is rejected with `superseded`.

### Fixed

- Sync: Ink written offline was lost if the page was reloaded, closed or crashed within a few seconds. Each stroke is stored on the device as soon as it is finished.
- Sync: With the same board open in two tabs of one browser, the first tab stopped receiving changes but still showed as connected.
- Documents: Undo after inserting or deleting a page could put ink back in the wrong place. The undo history is cleared when pages move.
- inksync: A stroke started while the next board was loading ended up on that board. It stays on the board where it was started.
