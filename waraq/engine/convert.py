"""Conversion in both directions. Everything runs on this computer."""
import html
import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import pikepdf

from .. import paths
from . import PdfError, content, geom, tools
from .document import atomic_write
from .render import clean

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
OFFICE_EXT = {".docx": "word", ".doc": "word", ".rtf": "word", ".odt": "word",
              ".xlsx": "excel", ".xls": "excel", ".ods": "excel", ".csv": "excel",
              ".pptx": "powerpoint", ".ppt": "powerpoint", ".odp": "powerpoint"}
HTML_EXT = {".html", ".htm"}


# ------------------------------------------------------------------------ to images / text

def to_images(r, idx, folder, stem, fmt, dpi, job, quality=92):
    Path(folder).mkdir(parents=True, exist_ok=True)
    out, pad = [], len(str(r.count))
    for n, i in enumerate(idx):
        job.step(n, len(idx), f"Page {i + 1}")
        im = r.image(i, dpi / 72, max_px=120_000_000)
        p = free_name(Path(folder) / f"{stem}-{i + 1:0{pad}d}.{fmt}")
        kw = dict(quality=quality) if fmt == "jpg" else {}
        atomic_write(p, lambda t: im.save(t, "JPEG" if fmt == "jpg" else "PNG", dpi=(dpi, dpi), **kw))
        out.append(str(p))
    return out


def to_text(r, idx, target, job):
    parts = []
    for n, i in enumerate(idx):
        job.step(n, len(idx), f"Page {i + 1}")
        parts.append(r.text(i))
    data = "\f".join(parts)
    if not data.strip():
        raise PdfError("There is no text in these pages. If this is a scan, run OCR first.")
    atomic_write(target, lambda t: Path(t).write_text(data, "utf-8-sig", newline="\r\n"))
    return target


def free_name(p):
    p = Path(p)
    if not p.exists():
        return p
    n = 2
    while (q := p.with_name(f"{p.stem} ({n}){p.suffix}")).exists():
        n += 1
    return q


# ----------------------------------------------------------------------------- to Word

def to_docx(pdf, r, idx, target, job):
    """Rebuild an editable document: paragraphs, headings by size, tables with rules, images."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    from . import fonts, shaping
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    sec = doc.sections[0]
    w, h = r.sizes[idx[0]]
    sec.page_width, sec.page_height = Pt(w), Pt(h)
    if w > h:
        sec.orientation = WD_ORIENT.LANDSCAPE
    sec.left_margin = sec.right_margin = Pt(min(72, w * 0.1))
    sec.top_margin = sec.bottom_margin = Pt(min(60, h * 0.08))
    usable = w - 2 * min(72, w * 0.1)
    any_text = False

    def add_par(text, st, align, holder=doc, para=None):
        p = para or holder.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        rtl = shaping.base_is_rtl(text)
        if rtl:
            p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        if align == "center":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(re.sub(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]", "", text))
        if st:
            size = max(1, round(st["size"] * 2) / 2)
            run.font.size = Pt(size)
            run.bold, run.italic = st["bold"], st["italic"]
            fam, _ = fonts.match_family(st["font_name"])
            run.font.name = fam
            rp = run._r.get_or_add_rPr()
            rp.rFonts.set(qn("w:cs"), fam)
            if rtl:
                rp.append(OxmlElement("w:rtl"))
                e = OxmlElement("w:szCs")
                e.set(qn("w:val"), str(int(size * 2)))
                rp.append(e)
            c = st["color"].lstrip("#")
            if c != "000000":
                run.font.color.rgb = RGBColor.from_string(c.upper())
        return p

    for n, i in enumerate(idx):
        job.step(n, len(idx), f"Page {i + 1}")
        if n:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        pw = r.sizes[i][0]
        runs = r.lines(i)
        tables = _tables(pdf, r, i, runs)
        items = []
        for t in tables:
            items.append((t["rect"][1], "table", t))
        for m in _images(pdf, i):
            items.append((m[0][1], "image", m))
        free = [x for x in runs if not any(_inside(x["rect"], t["rect"]) for t in tables)]
        for b in paragraphs(free):
            items.append((b["rect"][1], "text", b))
        for _, kind, x in sorted(items, key=lambda v: v[0]):
            if kind == "text":
                any_text = True
                st = r.style_at(i, x["lines"][0]["rect"])
                c = (x["rect"][0] + x["rect"][2]) / 2
                centred = abs(c - pw / 2) < 6 and x["rect"][0] > pw * 0.2 and len(x["lines"]) < 4
                add_par(x["text"], st, "center" if centred else None)
            elif kind == "table":
                any_text = True
                tb = doc.add_table(rows=len(x["cells"]), cols=len(x["cells"][0]))
                tb.style = "Table Grid"
                rtl = sum(shaping.base_is_rtl(c) for row in x["cells"] for c in row)
                if rtl > len(x["cells"]):
                    e = OxmlElement("w:bidiVisual")
                    tb._tbl.tblPr.append(e)
                    x["cells"] = [row[::-1] for row in x["cells"]]
                for a, row in enumerate(x["cells"]):
                    for b, c in enumerate(row):
                        add_par(c, None, None, para=tb.cell(a, b).paragraphs[0])
                doc.add_paragraph()
            else:
                rect, im = x
                buf = io.BytesIO()
                im.save(buf, "PNG")
                buf.seek(0)
                doc.add_picture(buf, width=Pt(min(rect[2] - rect[0], usable)))
    if not any_text and not any(_images(pdf, i) for i in idx):
        raise PdfError("There is nothing to convert on these pages.")
    atomic_write(target, lambda t: doc.save(t))
    return dict(target=target, text=any_text)


def _inside(a, b):
    cx, cy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    return b[0] - 2 <= cx <= b[2] + 2 and b[1] - 2 <= cy <= b[3] + 2


def paragraphs(runs):
    """Group lines into paragraphs. Also used by paragraph editing."""
    from . import shaping
    blocks = []
    for x in runs:
        h = x["rect"][3] - x["rect"][1]
        best = None
        for b in reversed(blocks[-12:]):
            l = b["lines"][-1]
            lh = l["rect"][3] - l["rect"][1]
            if abs(lh - h) > 0.18 * max(lh, h):
                continue
            pitch = x["rect"][1] - l["rect"][1]
            over = min(x["rect"][2], b["rect"][2]) - max(x["rect"][0], b["rect"][0])
            if not (0.5 * h < pitch < 1.75 * h and over > 0):
                continue
            if len(b["lines"]) > 1 and abs(pitch - b["pitch"]) > 0.25 * h:
                continue
            rtl = shaping.base_is_rtl(b["text"])
            edge = abs(x["rect"][2] - b["rect"][2]) if rtl else abs(x["rect"][0] - b["rect"][0])
            wide = max(b["rect"][2] - b["rect"][0], x["rect"][2] - x["rect"][0])
            short = l["rect"][2] - l["rect"][0] < 0.72 * wide
            mid = abs((x["rect"][0] + x["rect"][2]) - (b["rect"][0] + b["rect"][2])) / 2 < 3
            bullet = re.match(r"^\s*([•▪◦●\-–*]|\(?\w{1,3}[.)])\s", x["text"])
            if bullet or (short and not mid) or (edge > 3 * h and not mid):
                continue
            best = (b, pitch)
            break
        t = clean(x["text"])
        if best:
            b, b["pitch"] = best
            joiner = "" if b["text"].endswith("-") and t[:1].islower() else " "
            b["text"] = (b["text"][:-1] if joiner == "" else b["text"]) + joiner + t
            b["lines"].append(x)
            b["rect"] = geom.union([b["rect"], x["rect"]])
        else:
            blocks.append(dict(text=t, rect=x["rect"], lines=[x], pitch=h * 1.2))
    return blocks


def _images(pdf, i):
    out = []
    page = pdf.pages[i]
    g = geom.PageGeom(page)

    def hook(_, name, xo, ctm):
        rect = geom.rect(geom.mul(ctm, g.u2d), (0, 0, 1, 1))
        if rect[2] - rect[0] < 12 or rect[3] - rect[1] < 12:
            return
        try:
            out.append((rect, content.pil_from(xo).convert("RGB")))
        except Exception:
            pass
    try:
        content.Editor(pdf, image_hook=hook).scan(page)
    except Exception:
        pass
    return out


def _tables(pdf, r, i, runs):
    """Tables drawn with ruled lines."""
    try:
        import pdfplumber
        buf = tools._single(pdf, i)
        with pdfplumber.open(io.BytesIO(buf)) as pl:
            page = pl.pages[0]
            if len(page.chars) > 20000 or len(page.lines) + len(page.rects) > 3000 or pdf.pages[i].obj.get("/Rotate", 0):
                return []
            out = []
            for t in page.find_tables():
                rows = [[c for c in row.cells] for row in t.rows]
                if len(rows) < 2 or max(map(len, rows)) < 2:
                    continue
                cells = []
                for row in rows:
                    line = []
                    for c in row:
                        txt = ""
                        if c:
                            box = (c[0], c[1], c[2], c[3])
                            chars = []
                            for x in runs:
                                got = "".join(ch[0] for ch in x["chars"]
                                              if box[0] <= (ch[1] + ch[3]) / 2 <= box[2] and box[1] <= (ch[2] + ch[4]) / 2 <= box[3])
                                if got.strip():
                                    chars.append(clean(got.strip()))
                            txt = " ".join(chars)
                        line.append(txt)
                    cells.append(line)
                wd = max(map(len, cells))
                cells = [c + [""] * (wd - len(c)) for c in cells]
                if any(any(c) for c in cells):
                    out.append(dict(rect=t.bbox, cells=cells))
            return out
    except Exception:
        return []


# ------------------------------------------------------------------------------ to PDF

def images_to_pdf(files, target, job, size="fit"):
    """size: 'fit' (page takes the image's size) or 'a4'."""
    pdf = pikepdf.new()
    from . import pages
    for n, f in enumerate(files):
        job.step(n, len(files), Path(f).name)
        im0 = tools.open_image(f)
        for k in range(getattr(im0, "n_frames", 1) if im0.format in ("TIFF", None) else 1):
            im = im0
            if k or getattr(im0, "n_frames", 1) > 1:
                im0.seek(k)
                im = im0.copy()
                im.format = im0.format
            dpi = im.info.get("dpi", (96, 96))[0]
            dpi = float(dpi) if 30 <= float(dpi or 0) <= 1200 else 96
            w, h = im.width * 72 / dpi, im.height * 72 / dpi
            if size == "a4":
                W, H = (595.28, 841.89) if h >= w else (841.89, 595.28)
                s = min((W - 36) / w, (H - 36) / h)
                rect = ((W - w * s) / 2, (H - h * s) / 2, (W + w * s) / 2, (H + h * s) / 2)
            else:
                s = min(1, 14000 / max(w, h))
                W, H, rect = w * s, h * s, (0, 0, w * s, h * s)
            pages.blank(pdf, len(pdf.pages), 1, (W, H))
            page = pdf.pages[-1]
            raw = Path(f).read_bytes() if im.format == "JPEG" else None
            upright = raw and _plain_jpeg(raw)
            if upright:                             # original JPEG bytes, no quality loss
                xo = pdf.make_stream(raw, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image,
                                     Width=im.width, Height=im.height, BitsPerComponent=8,
                                     ColorSpace=pikepdf.Name("/DeviceGray" if upright == "L" else "/DeviceRGB"),
                                     Filter=pikepdf.Name.DCTDecode)
                x0, y0, x1, y1 = rect
                content.draw_on_page(pdf, page, b"q %.3f 0 0 %.3f %.3f %.3f cm /IM Do Q" % (x1 - x0, y0 - y1, x0, y1),
                                     xobjects={"IM": pdf.make_indirect(xo)})
            else:
                content.insert_image(pdf, page, im, rect)
    atomic_write(target, lambda t: pdf.save(t))
    return target


def _plain_jpeg(raw):
    from PIL import Image
    im = Image.open(io.BytesIO(raw))
    return im.mode if im.mode in ("RGB", "L") and im.getexif().get(274, 1) == 1 else None


def find_libreoffice():
    for v in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(v):
            p = Path(os.environ[v]) / "LibreOffice/program/soffice.exe"
            if p.is_file():
                return str(p)
    return shutil.which("soffice") if sys.platform != "win32" else None


def find_browser():
    for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            if os.environ.get(v) and (Path(os.environ[v]) / rel).is_file():
                return str(Path(os.environ[v]) / rel)
    for n in ("chromium", "google-chrome", "chromium-browser"):
        if shutil.which(n):
            return shutil.which(n)
    return os.environ.get("WARAQ_BROWSER")


def has_office(kind):
    if sys.platform != "win32":
        return False
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                                       {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint"}[kind] + ".Application"))
        return True
    except OSError:
        return False


PS = {
    "word": "$a=New-Object -ComObject Word.Application;$a.Visible=$false;$a.DisplayAlerts=0;$a.AutomationSecurity=3;"
            "try{$d=$a.Documents.Open($env:WRQ_IN,$false,$true);$d.ExportAsFixedFormat($env:WRQ_OUT,17);$d.Close(0)}"
            "finally{$a.Quit()}",
    "excel": "$a=New-Object -ComObject Excel.Application;$a.Visible=$false;$a.DisplayAlerts=$false;$a.AutomationSecurity=3;"
             "try{$d=$a.Workbooks.Open($env:WRQ_IN,0,$true);$d.ExportAsFixedFormat(0,$env:WRQ_OUT);$d.Close($false)}"
             "finally{$a.Quit()}",
    "powerpoint": "$a=New-Object -ComObject PowerPoint.Application;$a.AutomationSecurity=3;"
                  "try{$d=$a.Presentations.Open($env:WRQ_IN,-1,0,0);$d.SaveAs($env:WRQ_OUT,32);$d.Close()}"
                  "finally{$a.Quit()}",
}


def office_to_pdf(src, target, job):
    """Microsoft Office if installed, else LibreOffice, else a simplified built-in conversion."""
    src = Path(src)
    kind = OFFICE_EXT.get(src.suffix.lower())
    if not kind:
        raise PdfError(f"'{src.name}' is not a Word, Excel or PowerPoint file.")
    job.step(0, 0, f"Converting {src.name}")
    with tempfile.TemporaryDirectory(dir=paths.sub("temp"), ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "out.pdf"
        safe = Path(tmp) / ("in" + src.suffix.lower())
        shutil.copyfile(src, safe)
        if has_office(kind):
            code, _, err = job.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                    "-Command", "$ErrorActionPreference='Stop';" + PS[kind]],
                                   env={**os.environ, "WRQ_IN": str(safe), "WRQ_OUT": str(out)})
            how = "Microsoft Office"
            if out.exists():
                return _finish(out, target, how)
        lo = find_libreoffice()
        if lo:
            code, o, err = job.run([lo, f"-env:UserInstallation={Path(tmp, 'lo').as_uri()}", "--headless", "--norestore",
                                    "--convert-to", "pdf:" + {"word": "writer", "excel": "calc", "powerpoint": "impress"}[kind]
                                    + "_pdf_Export", "--outdir", tmp, str(safe)])
            made = Path(tmp) / "in.pdf"
            if made.exists():
                return _finish(made, target, "LibreOffice")
        if src.suffix.lower() in (".docx", ".xlsx", ".csv"):
            page = Path(tmp) / "doc.html"
            page.write_text(_docx_html(safe) if kind == "word" else _sheet_html(safe), "utf-8")
            html_to_pdf(page, out, job)
            return _finish(out, target, "the built-in converter")
    raise PdfError(f"Converting {src.suffix} files needs Microsoft Office or the free LibreOffice, and neither was found. "
                   "Without them only .docx, .xlsx and .csv can be converted, in a simplified form.")


def _finish(made, target, how):
    with pikepdf.open(made) as p:
        n = len(p.pages)
    atomic_write(target, lambda t: shutil.copyfile(made, t))
    return dict(target=str(target), engine=how, pages=n)


_CSS = ("<meta charset=utf-8><style>@page{size:A4;margin:18mm}body{font:11pt Calibri,'Segoe UI',Arial,sans-serif}"
        "table{border-collapse:collapse;margin:6pt 0}td,th{border:.5pt solid #999;padding:2pt 5pt;vertical-align:top}"
        "img{max-width:100%}h2{page-break-after:avoid}</style>")


def _docx_html(p):
    import mammoth
    with open(p, "rb") as f:
        body = mammoth.convert_to_html(f).value
    body = re.sub(r"<(p|h[1-6]|li|table)(?=[ >])", r'<\1 dir="auto"', body)
    return "<!doctype html>" + _CSS + body


def _sheet_html(p):
    rows = []
    if p.suffix == ".csv":
        import csv
        with open(p, encoding="utf-8-sig", errors="replace", newline="") as f:
            rows = [("", list(csv.reader(f)))]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
        for ws in wb:
            if ws.sheet_state == "visible":
                rows.append((ws.title, [["" if c is None else str(c) for c in r] for r in ws.iter_rows(values_only=True)]))
    out = ["<!doctype html>", _CSS]
    for title, data in rows:
        while data and not any(data[-1]):
            data.pop()
        w = max((max((i + 1 for i, c in enumerate(r) if c), default=0) for r in data), default=0)
        out.append(f"<h2 dir=auto>{html.escape(title)}</h2><table>" if title else "<table>")
        for r in data:
            out.append("<tr>" + "".join(f"<td dir=auto>{html.escape(c)}</td>" for c in r[:w]) + "</tr>")
        out.append("</table>")
    return "".join(out)


def html_to_pdf(src, target, job):
    """Printed by the browser engine that ships with Windows (Microsoft Edge), with networking off."""
    exe = find_browser()
    if not exe:
        raise PdfError("Microsoft Edge was not found, and it is needed to convert web pages.")
    with tempfile.TemporaryDirectory(dir=paths.sub("temp"), ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "out.pdf"
        cmd = [exe, "--headless", "--disable-gpu", "--no-first-run", "--disable-extensions",
               "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>", f"--user-data-dir={Path(tmp, 'p')}",
               "--no-pdf-header-footer", f"--print-to-pdf={out}", Path(src).resolve().as_uri()]
        if sys.platform != "win32" and hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")
        code, _, err = job.run(cmd, timeout=180)
        if not out.exists():
            raise PdfError("The web page could not be converted: " + err.decode("utf-8", "replace").strip()[-200:])
        return _finish(out, target, "Microsoft Edge" if sys.platform == "win32" else "Chromium")


def any_to_pdf(src, target, job):
    ext = Path(src).suffix.lower()
    if ext in IMAGE_EXT:
        return dict(target=images_to_pdf([src], target, job), engine="built in")
    if ext in HTML_EXT:
        return html_to_pdf(src, target, job)
    return office_to_pdf(src, target, job)
