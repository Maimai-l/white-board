### Changed

- inksync: An operation that contains an invalid stroke is rejected as a whole. Previously the invalid strokes were skipped without notice.
- inksync: Coordinates above 10^15 in operations are rejected. Existing files are not affected.
- inksync: `Hub.replace_board` accepts `moved`, which describes how the content moved, so that ink written offline follows it.

### Fixed

- Sync: After the name or background was changed offline, a device no longer received changes from others after it reconnected.
- Sync: Ink that was erased, restored and moved offline returned to its old place on that device after it reconnected.
- Documents: Ink written offline appeared on another page if a page had been inserted or deleted in the meantime.
- Sync: Ink written offline was not sent after an interface error, although the status was online.
- Sync: Ink that could not be accepted stayed visible on the device where it was written, but was missing on others.
- Sync: A stroke with extremely large coordinates made the page stop responding.
- Storage: A new name, folder or background was lost if the computer lost power within a few seconds.
