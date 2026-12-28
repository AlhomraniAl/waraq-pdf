# Features and limitations, version 1.0.0

## Tested, and on what

Automated tests (94) ran on **Linux**, with the interface in Chromium, the same engine family as WebView2.
**Nothing has been run on Windows yet.** `build.bat` and the GitHub workflow run the same tests there.
Written for Windows but not yet run: the window itself, file dialogs, drag and drop from Explorer, conversion through
Microsoft Office, "Show in folder", the installer, and printing to a real printer.

## Implemented

**Reading**: tabs, continuous / single / two-page view, fit width and page, zoom 10-1600%, thumbnails, bookmarks, links,
search with highlighting (ignores Arabic vowel marks and letter variants), select and copy, full screen, presentation,
light / dark / system theme, inverted pages, interface scaling 80-175%, remembers page and zoom, split screen with
optional linked scrolling, printing.

**Editing**: change existing text by line or paragraph with reflow; add text; font, size, colour, alignment, bold, italic,
underline, strikethrough; move and widen text; delete text. Insert, move, resize, rotate, crop, replace, delete pictures.

**Annotation**: highlight, underline, strikethrough, pen, marker, rectangle, ellipse, line, arrow, comments, text boxes,
callouts, eraser that cuts strokes, colour / thickness / opacity / fill, comment list, flatten. Drawn or image signatures,
saved locally; name and date.

**Pages**: insert blank or from another PDF, replace, delete, duplicate, extract, drag to reorder, rotate, split (every N,
ranges, bookmarks), merge with bookmarks, page numbers, headers, footers, text and image watermarks.

**Conversion**: PDF to Word, PNG, JPG, text; pictures, Word, Excel, PowerPoint and HTML to PDF.

**OCR**: Arabic and English included, more languages can be added; searchable output with the scan unchanged; batch.

**Tools**: compress, AES-256 passwords and permissions, remove protection, unlock with owner password, compare two versions,
bookmarks editor, attachments, metadata edit / remove, permanent redaction, repair, batch processing (11 actions).

**Reliability**: undo / redo with history, recovery after a crash, session restore, recents, favourites, custom shortcuts and
toolbar, progress and cancel for long work, Unicode and Arabic file names.

## Limitations

- **Editing text** replaces the font with the closest installed one when the original is not on the computer. PDFs normally
  embed only the letters they use. Rotated text, text drawn as outlines and text in scans cannot be edited in place.
  Mixed styles inside an edited paragraph become one style.
- **Existing text stays put** when a longer replacement needs more lines; it does not push the content below it.
- **Pictures** inside nested groups (form XObjects) can be redacted but not moved.
- **PDF to Word** is a reconstruction. Columns, exact positions, borderless tables, headers and vector drawings are simplified.
- **Word, Excel and PowerPoint to PDF** need Microsoft Office or LibreOffice for full layout. Without them, .docx, .xlsx and
  .csv convert in a simplified form, and PowerPoint and older formats do not convert.
- **HTML to PDF** does not download online pictures or styles, because the app works offline.
- **Arabic** uses the standard joined letter forms. Decorative ligatures and precise vowel mark placement are not supported.
- **OCR** quality depends on the scan. There is no deskewing, and handwriting is not supported.
- **Signatures** are pictures, not certificate-based digital signatures. Editing a digitally signed file invalidates it.
- **PDF forms** are displayed and can be flattened, but not filled in.
- **Permissions** are honoured by this app, but some other programs ignore them. Only the open password locks content.
- **Printing** sends page images at up to 300 dpi, not vector data.
- **Undo** keeps up to 60 steps or 3 GB per document. The 1,500-page interface test and 2,000-page engine test pass; heavy
  files of hundreds of megabytes will take longer per edit.
- **Redaction** cannot find your text in other places by itself: check bookmarks, attachments and properties too. A long line
  or a simple shape that only crosses the area is covered, not cut.
- The installer is an unsigned .exe; there is no .msi.
