### Added

- inksync: `Hub.on` accepts the event `kept`, which reports a version changed by another program that was stored as a new board.

### Changed

- Storage: Renaming, filing or deleting a board whose file is missing has no effect. Previously the change was shown and was lost when the file returned.

### Fixed

- Storage: Ink that was saved could be lost if a sync service or a restored backup replaced the file of an open board. The ink is written back and the other version becomes a separate board.
- Storage: A board opened read-only because its file was missing or incomplete stayed read-only after the file returned. It now opens within seconds.
- Storage: A separate board made from a version changed elsewhere did not appear in the library until the next refresh.
- Sync: A device that reconnected kept showing old content if the board file had been replaced in the meantime.
- Storage: The application did not start if the storage directory contained a pipe with the name of a board.
