### Changed

- PDF pages are read in a separate process. Turning the pages of a PDF takes less time. The process uses about 40 MB of memory, starts with the first PDF, and exits after ten minutes without use.

### Fixed

- Certain damaged PDF files made the application quit during import, or each time a damaged page was displayed, and strokes from the last few seconds were lost. The application now stays open. A file that cannot be read is refused, and a page that cannot be drawn stays empty while the other pages and all strokes remain available.
- A PDF page that could not be drawn in a reasonable time blocked the pages of every other PDF and prevented the application from quitting. Drawing now stops after 30 seconds, or after 120 seconds during an export.
