### Changed

- Documents: Pages of a PDF are drawn in a separate process that uses about 40 MB of memory. It starts when first needed and exits after 10 minutes without use.
- Documents: Drawing a PDF page stops after 90 seconds, or after 5 minutes during an export. The page then stays empty and is tried again later, or the export fails.

### Fixed

- Documents: Certain damaged PDF files made the application quit during import, and strokes from the last few seconds were lost.
- Documents: A PDF page that could not be drawn made the application quit each time the page was displayed.
- Documents: A PDF page that took very long to draw blocked the pages of all other PDFs and kept the application from quitting.
