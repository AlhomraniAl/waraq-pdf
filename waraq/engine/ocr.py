"""Offline OCR with Tesseract. The scan is untouched; recognised words go in as invisible text."""
import csv
import io
import os
import re
import shutil
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .. import paths
from . import PdfError, content, fonts, geom, shaping

LANG_NAMES = {"ara": "Arabic", "eng": "English", "fra": "French", "deu": "German", "spa": "Spanish",
              "tur": "Turkish", "urd": "Urdu", "fas": "Persian", "heb": "Hebrew", "ita": "Italian",
              "rus": "Russian", "hin": "Hindi", "por": "Portuguese", "ind": "Indonesian"}


def find_tesseract():
    exe = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    spots = [paths.bundle_dir() / "tesseract" / exe]
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(var):
            spots.append(Path(os.environ[var]) / "Tesseract-OCR" / exe)
    for s in spots:
        if s.is_file():
            return str(s)
    return shutil.which("tesseract")


def tessdata():
    """{language code: folder}. Extra models can be dropped into the user's tessdata folder."""
    out = {}
    for d in (paths.sub("tessdata"), paths.bundle_dir() / "tessdata"):
        if d.is_dir():
            for f in d.glob("*.traineddata"):
                if f.stem != "osd":
                    out[f.stem] = d
    return out


def languages():
    return [dict(code=c, name=LANG_NAMES.get(c, c)) for c in sorted(tessdata(), key=lambda c: (c not in ("ara", "eng"), c))]


@lru_cache(maxsize=1)
def _faces():
    cat = fonts.catalog()
    return [fonts.get_face(f)[0] for f in [*fonts.FALLBACKS, *cat] if f in cat][:12]


def recognise(im, langs, job, dpi=300):
    """[(text, (x0, y0, x1, y1) px, confidence, (block, par, line))]

    On mixed Arabic/English pages Tesseract's layout step can skip whole lines without saying
    so. Lines of ink that produced no words are therefore read again, one line at a time.
    """
    im = im.convert("L")
    words = _tesseract(im, langs, job, dpi, 3)
    for n, (x0, y0, x1, y1) in enumerate(_unread(im, words, dpi)):
        pad = round((y1 - y0) * 0.35)
        crop = Image.new("L", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), 255)
        crop.paste(im.crop((x0, y0, x1, y1)), (pad, pad))
        best, k = [], 1
        for zoom, psm in ((1, 7), (1.5, 7), (1, 6)):         # a line can fail at one size and read at another
            big = crop.resize((round(crop.width * zoom), round(crop.height * zoom)), Image.LANCZOS)
            got = [w for w in _tesseract(big, langs, job, round(dpi * zoom), psm) if w[2] >= 45]
            if sum(len(w[0]) for w in got) > sum(len(w[0]) for w in best):
                best, k = got, zoom
            if best and sum(w[1][2] - w[1][0] for w in best) / k > 0.6 * (x1 - x0):
                break
        for t, (a, b, c, d), conf, _ in best:
            words.append((t, (round(a / k) + x0 - pad, round(b / k) + y0 - pad, round(c / k) + x0 - pad,
                              round(d / k) + y0 - pad), conf, (10_000 + n, 1, 1)))
    return words


def _unread(im, words, dpi):
    """Boxes of text-like lines that no recognised word covers."""
    arr = np.array(im)
    _, ink = cv2.threshold(arr, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if ink.mean() > 0.35:                                   # a photo, not a page of text
        return []
    for _, (x0, y0, x1, y1), _, _ in words:
        m = round((y1 - y0) * 0.3)
        ink[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m] = 0
    joined = cv2.dilate(ink, np.ones((max(3, dpi // 45), max(9, dpi // 7)), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(joined)
    out = []
    for x, y, w, h, _ in st[1:n]:
        dens = ink[y:y + h, x:x + w].mean()
        if dpi * 0.09 < h < dpi * 0.8 and w > h * 1.5 and 0.03 < dens < 0.5:
            out.append((int(x), int(y), int(x + w), int(y + h)))
    return sorted(out, key=lambda b: b[1])[:60]


def _tesseract(im, langs, job, dpi, psm):
    exe = find_tesseract()
    if not exe:
        raise PdfError("The OCR engine (Tesseract) was not found. Reinstall the app, or install Tesseract OCR.")
    have = tessdata()
    missing = [l for l in langs if l not in have]
    if missing or not langs:
        raise PdfError("OCR language not installed: " + ", ".join(missing) if missing else "Choose an OCR language.")
    with tempfile.TemporaryDirectory(dir=paths.sub("temp")) as tmp:
        folders = {have[l] for l in langs}
        if len(folders) == 1:
            data = folders.pop()
        else:                                          # languages from two folders: gather them
            data = Path(tmp) / "td"
            data.mkdir()
            for l in langs:
                shutil.copy(have[l] / f"{l}.traineddata", data)
        im.save(Path(tmp) / "p.png", dpi=(dpi, dpi))
        env = {**os.environ, "OMP_THREAD_LIMIT": "2"}
        code, out, err = job.run([exe, "p.png", "stdout", "--tessdata-dir", str(data), "-l", "+".join(langs),
                                  "--dpi", str(dpi), "--psm", str(psm), "-c", "tessedit_create_tsv=1"],
                                 cwd=tmp, env=env)
    if code:
        raise PdfError("OCR failed: " + err.decode("utf-8", "replace").strip()[-300:])
    words = []
    for r in csv.DictReader(io.StringIO(out.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE):
        t = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", r.get("text") or "").strip()
        if r.get("level") == "5" and t and float(r["conf"]) >= 20:
            x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
            words.append((t, (x, y, x + w, y + h), float(r["conf"]),
                          (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))))
    return words


def lay_text(pdf, page, words, scale):
    """Place the words invisibly. One line at a time, left to right as painted."""
    used, names, ops = {}, {}, []
    lines = {}
    for w in words:
        lines.setdefault(w[3], []).append(w)
    for key in sorted(lines, key=lambda k: min(w[1][1] for w in lines[k]) if k[0] >= 10_000 else -1):
        ws = lines[key]
        y0, y1 = min(w[1][1] for w in ws) / scale, max(w[1][3] for w in ws) / scale
        size = max(2, (y1 - y0) * 0.8)
        base = y1 - (y1 - y0) * 0.22
        ws = sorted(ws, key=lambda w: w[1][0])
        for n, (text, (x0, _, x1, _), _, _) in enumerate(ws):
            rtl = shaping.base_is_rtl(text)
            sh = shaping.shape(text)
            face = next((f for f in _faces() if all(f.has(d) for d, _ in sh)), None)
            if face is None:
                face = _faces()[0]
            order = shaping.visual_order([s[0] for _, s in sh], rtl)
            seq = [(sh[i][0], sh[i][1]) for i, _ in order]
            wd = sum(face.width(d) for d, _ in seq) * size / 1000 or 1
            end = ws[n + 1][1][0] / scale if n + 1 < len(ws) else None
            f = names.setdefault(face, f"WF{len(names)}")
            codes = ""
            for d, s in seq:
                g = face.gid(d)
                used.setdefault(face, {}).setdefault(g, s)
                codes += f"{g:04X}"
            sx = max(0.05, (x1 - x0) / scale / wd)
            ops.append(f"BT /{f} {size:.3f} Tf 3 Tr {sx:.4f} 0 0 -1 {x0 / scale:.2f} {base:.2f} Tm <{codes}> Tj ET")
            if end and face.has(" "):                 # a real space keeps words apart when copied
                g = face.gid(" ")
                used[face].setdefault(g, " ")
                gap = max(end - x1 / scale, 0.5)
                ops.append(f"BT /{f} {size:.3f} Tf 3 Tr {gap / (face.width(' ') * size / 1000 or 1):.4f} 0 0 -1 "
                           f"{x1 / scale:.2f} {base:.2f} Tm <{g:04X}> Tj ET")
    if ops:
        content.draw_on_page(pdf, page, "\n".join(ops).encode(),
                             {names[f]: fonts.embed(pdf, f, u) for f, u in used.items()})


def ocr_document(pdf, renderer, idx, langs, job, skip_text=True, dpi=300):
    """Returns dict(done, skipped, words, confidence)."""
    done = skipped = total = 0
    conf = []
    for n, i in enumerate(idx):
        job.step(n, len(idx), f"Page {i + 1}")
        if skip_text and sum(not c[0].isspace() for c in renderer.chars(i)) > 20:
            skipped += 1
            continue
        w, h = renderer.sizes[i]
        d = min(dpi, 72 * 9000 / max(w, h))
        im = renderer.image(i, d / 72, annots=False)
        words = recognise(im, langs, job, round(d))
        lay_text(pdf, pdf.pages[i], words, im.width / w)
        done += 1
        total += len(words)
        conf += [x[2] for x in words]
    job.step(len(idx), len(idx))
    return dict(done=done, skipped=skipped, words=total,
                confidence=round(sum(conf) / len(conf)) if conf else None)
