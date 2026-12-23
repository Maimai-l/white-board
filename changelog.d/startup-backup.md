### Changed

- Storage: Backups made before an update are kept by date: the latest 5, and the first one of each of the last 7 days and 8 weeks with a backup.
- Storage: When the disk has no room for a backup, the app starts without it and displays a message.

### Fixed

- Storage: Backups made before an update did not contain the original PDF and image files, so document boards could not be restored from them.
- Storage: The app did not start after an update when the backup of the boards took longer than 20 s.
- Mac: The app closed without an explanation when the storage directory could not be opened or no port was free. A window states the reason.
- Mac: Files could not be opened from Finder after the storage directory had been changed.
- Mac: Files opened from Finder while the window was loading were placed outside the current folder, and a file that could not be opened was not reported.
- Mac: The app returned to the previous storage directory without a message when the selected one could not be used.
- Mac: The window buttons covered the toolbar after the storage directory had been changed.
