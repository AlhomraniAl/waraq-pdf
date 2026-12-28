# Architecture

```
main.py                  entry point
waraq/app.py             window, single instance, start-up and shutdown   (the only Windows-specific module)
waraq/server.py          private local link between window and engine
waraq/api.py             one method per action the interface can ask for
waraq/store.py           settings, recents, favourites, signatures
waraq/engine/            PDF engine; knows nothing about the interface
  document.py            open documents, revisions, undo, saving, recovery
  render.py              PDFium: page images, characters, search
  content.py             content stream interpreter: removes or changes glyphs, images, paths
  shaping.py typeset.py fonts.py    Arabic joining, bidi order, line breaking, font embedding
  annots.py pages.py tools.py       annotations; page tools; redaction, protection, compression, repair
  ocr.py convert.py compare.py jobs.py
waraq/ui/                interface: plain HTML, CSS and JavaScript modules, no build step
tests/                   engine, interface (real browser) and start-up tests
packaging/ build.ps1     PyInstaller, Inno Setup
```

## Stack, and why it differs from the brief

| Brief | Used | Reason |
|---|---|---|
| PySide6 | WebView2 window through pywebview | The interface could be driven end to end by automated tests while it was written; PySide6 was not available in the build environment. It ships no browser engine of its own. |
| PyMuPDF | PDFium (pypdfium2) and an own content editor | PyMuPDF is AGPL or paid. PDFium is the engine in Chrome, under a permissive licence. |
| pikepdf | pikepdf | As asked. All structural work. |
| OCR | Tesseract 5 | Runs offline, supports Arabic and English. |

## Decisions that protect documents

- **Every change writes a complete new PDF** in a private folder, then reopens it to prove it is readable. Undo returns
  to an exact earlier file. A crash loses nothing. The cost is disk space and a short delay on very large files.
- **The user's file is written only by Save**, through a temporary file and an atomic swap, after the first overwrite
  has been approved. Changes made by another program in the meantime are detected.
- **Redaction** removes glyphs, paints over image pixels, drops vector shapes that lie inside the area, annotations,
  hidden alternative text and thumbnails, then extracts the page again to check. If anything cannot be removed
  precisely, the page becomes an image. Undo history is erased.
- **Local link**: 127.0.0.1 only, random port, 256-bit key per session, Host header check, strict content policy.
