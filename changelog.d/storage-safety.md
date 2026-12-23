### Changed

- Storage: A storage directory can be open in only one process at a time. A second instance does not start and reports the reason.
- inksync: `FileStorage` locks its directory, raises `inksync.dirlock.StorageBusyError` when another process holds it, and accepts `convert_copy` and `lock_wait`.
- inksync: A board whose file was missing at startup still exists for `Hub.exists` and opens read-only, but is not listed. `create` does not replace it.

### Fixed

- Storage: A board restored from the trash on another computer was still deleted permanently on this one after 30 days, or when the trash was emptied.
- Storage: A board whose file was away when it was opened could return to the trash after it had been restored, and was then deleted permanently.
- Storage: Choosing to edit anyway on a board whose file was missing started an empty board in its place. The board now stays read-only until its file returns.
- Storage: Empty folders, the board order and the current board were lost when `space.json` could not be read for a moment at startup.
- Storage: Renaming a board while it was being opened could bring back the old name.
- Storage: Files left in the storage directory by a write that was cut short are removed at the next start.
- Storage: The reason sent to every device for a board that could not be opened included the full path on the Mac.
- Storage: Two instances that used the same storage directory overwrote each other's ink.
- Storage: A board file changed by a sync service or a restored backup was overwritten at the next save. The other version is kept as a separate board.
- Storage: A board whose file was temporarily missing opened as an empty board that could be written on. It opens read-only.
- Storage: Renaming a board whose file could not be read at startup cleared its canvas size, folder and document pages.
- Storage: Empty folders, the board order and the current board were lost when the conversion from 1.0.x was interrupted.
