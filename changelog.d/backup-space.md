### Changed

- Storage: When the disk has no room for a new backup of the boards, the oldest backups are deleted first. The latest two complete ones are always kept.

### Fixed

- Mac: Strokes could be lost when the storage directory was changed while boards could not be saved. The directory stays the same, and a message states the reason.
