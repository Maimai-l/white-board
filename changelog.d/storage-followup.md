### Added

- inksync: `Hub.on` accepts the event `kept`, which reports a version changed by another program that was stored as a new board.

### Changed

- Storage: Renaming, filing or deleting a board whose file is missing has no effect. Previously the change was shown and was lost when the file returned.
- Storage: Renaming or deleting a folder leaves boards whose files are missing in the folder, and the folder stays in the list.

### Fixed

- Storage: Ink that was saved could be lost if an older file replaced the file of an open board. Erased strokes, names and backgrounds also went back. The newer content is now restored.
- Storage: If two computers had changed a board separately, one version could be lost when a sync service replaced the file. The version in memory is now stored as a separate board.
- Storage: Editing a read-only board just after its file had finished downloading showed an empty board.
- Storage: A board opened read-only because its file was missing or incomplete stayed read-only after the file returned. It now opens within seconds.
- Storage: A separate board made from a version changed elsewhere did not appear in the library until the next refresh.
- Sync: A device that reconnected kept showing old content if the board file had been replaced in the meantime.
- Storage: The application did not start if the storage directory contained a pipe with the name of a board.
