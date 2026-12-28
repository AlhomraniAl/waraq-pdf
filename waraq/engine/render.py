"""PDFium access: page images, characters, search. PDFium is not thread safe, so every
call goes through one lock."""
import ctypes
import io
import re
import threading
import unicodedata as ud
from collections import OrderedDict

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from . import NeedPassword, PdfError, geom

LOCK = threading.RLock()


class Renderer:
    def __init__(self, path, password=None):
        self.path = path
        self._text = OrderedDict()
        with LOCK:
            try:
                self.doc = pdfium.PdfDocument(str(path), password=password or None)
                self.count = len(self.doc)
                self.sizes = [tuple(round(v, 3) for v in self.doc.get_page_size(i)) for i in range(self.count)]
            except pdfium.PdfiumError as e:
                if "password" in str(e).lower():
                    raise NeedPassword("This document is protected. Enter its password.")
                raise PdfError("This file could not be read as a PDF. Try File > Repair a damaged PDF.") from e

    def close(self):
        with LOCK:
            if self.doc:
                self.doc.close()
                self.doc = None

    def image(self, i, scale, annots=True, max_px=40_000_000):
        w, h = self.sizes[i]
        scale = min(scale, (max_px / max(w * h, 1)) ** 0.5)
        with LOCK:
            if self.doc is None:
                raise PdfError("This version of the document has been replaced.")
            page = self.doc[i]
            try:
                bmp = page.render(scale=scale, may_draw_forms=annots, draw_annots=annots, rev_byteorder=True)
                im = bmp.to_pil().copy()
                bmp.close()
            finally:
                page.close()
        return im.convert("RGB") if im.mode != "L" else im

    def chars(self, i):
        """[(char, x0, y0, x1, y1)] in reading order, display space. Newlines have no box."""
        if i in self._text:
            self._text.move_to_end(i)
            return self._text[i]
        out = []
        with LOCK:
            if self.doc is None:
                raise PdfError("This version of the document has been replaced.")
            page = self.doc[i]
            tp = page.get_textpage()
            try:
                g = page_geom(page, self.sizes[i])
                n = tp.count_chars()
                r = raw.FS_RECTF()
                high = None
                for k in range(n):
                    u = raw.FPDFText_GetUnicode(tp, k)
                    if 0xD800 <= u < 0xDC00:
                        high = u
                        continue
                    if 0xDC00 <= u < 0xE000 and high:
                        u = 0x10000 + ((high - 0xD800) << 10) + (u - 0xDC00)
                    high = None
                    if u in (0, 0xFFFE, 0xFFFF):
                        continue
                    ch = chr(u)
                    if ch in "\r\n":
                        if ch == "\n":
                            out.append(("\n", 0, 0, 0, 0))
                        continue
                    if not raw.FPDFText_GetLooseCharBox(tp, k, ctypes.byref(r)):
                        continue
                    b = geom.rect(g, (r.left, r.bottom, r.right, r.top))
                    out.append((ch, *[round(v, 2) for v in b]))
            finally:
                tp.close()
                page.close()
        self._text[i] = out
        while len(self._text) > 60:
            self._text.popitem(last=False)
        return out

    def lines(self, i):
        """Runs of text on one line: dict(text, rect, chars, eol). A wide gap starts a new run."""
        runs, cur, last = [], [], None

        def flush(eol):
            """One physical line. Wide gaps (columns, table cells) are found in visual order, so
            mixed right-to-left and left-to-right words on a line stay together."""
            nonlocal cur
            ink = sorted((c for c in cur if not c[0].isspace()), key=lambda c: c[1])
            if ink:
                size = max(c[4] - c[2] for c in ink)
                cuts, right = [], ink[0][3]
                for c in ink[1:]:
                    if c[1] - right > size * 1.1:
                        cuts.append((right + c[1]) / 2)
                    right = max(right, c[3])
                parts, seg = {}, 0
                for c in cur:
                    if not c[0].isspace():
                        seg = sum(c[1] > x for x in cuts)
                    parts.setdefault(seg, []).append(c)
                for p in parts.values():
                    while p and p[-1][0].isspace():
                        p.pop()
                    while p and p[0][0].isspace():
                        p.pop(0)
                    if p:
                        runs.append(dict(text="".join(c[0] for c in p), chars=p, eol=False,
                                         rect=geom.union(c[1:] for c in p if not c[0].isspace())))
            if runs and eol:
                runs[-1]["eol"] = True
            cur = []
        for c in self.chars(i):
            if c[0] == "\n":
                flush(True)
                last = None
                continue
            if not c[0].isspace():
                if last and min(c[4], last[4]) - max(c[2], last[2]) < 0.2 * min(c[4] - c[2], last[4] - last[2]):
                    flush(True)
                last = c
            cur.append(c)
        flush(True)
        return runs

    def text(self, i):
        out = []
        for r in self.lines(i):
            out.append(clean(r["text"]) + ("\n" if r["eol"] else "\t"))
        return "".join(out)

    def style_at(self, i, rect):
        """Font, size and colour of the first character inside a display rectangle."""
        with LOCK:
            if self.doc is None:
                raise PdfError("This version of the document has been replaced.")
            page = self.doc[i]
            tp = page.get_textpage()
            try:
                g = page_geom(page, self.sizes[i])
                r = raw.FS_RECTF()
                for k in range(tp.count_chars()):
                    if raw.FPDFText_GetUnicode(tp, k) <= 32:
                        continue
                    raw.FPDFText_GetLooseCharBox(tp, k, ctypes.byref(r))
                    b = geom.rect(g, (r.left, r.bottom, r.right, r.top))
                    if not (rect[0] <= (b[0] + b[2]) / 2 <= rect[2] and rect[1] <= (b[1] + b[3]) / 2 <= rect[3]):
                        continue
                    m = raw.FS_MATRIX()
                    raw.FPDFText_GetMatrix(tp, k, ctypes.byref(m))
                    full = geom.mul((m.a, m.b, m.c, m.d, 0, 0), g)
                    size = raw.FPDFText_GetFontSize(tp, k) * (full[2] ** 2 + full[3] ** 2) ** 0.5
                    flags = ctypes.c_int()
                    ln = raw.FPDFText_GetFontInfo(tp, k, None, 0, ctypes.byref(flags))
                    buf = ctypes.create_string_buffer(max(ln, 1))
                    raw.FPDFText_GetFontInfo(tp, k, buf, ln, ctypes.byref(flags))
                    name = buf.value.decode("utf-8", "replace")
                    c = [ctypes.c_uint() for _ in range(4)]
                    raw.FPDFText_GetFillColor(tp, k, *[ctypes.byref(v) for v in c])
                    low = name.lower()
                    ox, oy = ctypes.c_double(), ctypes.c_double()
                    raw.FPDFText_GetCharOrigin(tp, k, ctypes.byref(ox), ctypes.byref(oy))
                    base = geom.pt(g, ox.value, oy.value)
                    return dict(font_name=name, size=round(size, 2), baseline=base[1],
                                color="#%02x%02x%02x" % tuple(v.value for v in c[:3]),
                                bold="bold" in low or raw.FPDFText_GetFontWeight(tp, k) >= 600,
                                italic="italic" in low or "oblique" in low or bool(flags.value & 64),
                                upright=abs(full[1]) < 0.02 * max(abs(full[0]), 1e-6) and full[0] > 0)
            finally:
                tp.close()
                page.close()
        return None

    def search(self, i, needle, case=False, whole=False):
        """Rectangles (lists of display rects, one list per hit) plus a snippet."""
        chars = self.chars(i)
        norm, idx = [], []
        for k, c in enumerate(chars):
            ch = " " if c[0].isspace() else c[0]
            for x in fold(ch, case):
                if x == " " and norm and norm[-1] == " ":
                    continue
                norm.append(x)
                idx.append(k)
        q = re.sub(r"\s+", " ", "".join(x for ch in needle for x in fold(ch, case))).strip()
        if not q:
            return []
        hay = "".join(norm)
        out, at = [], 0
        while True:
            at = hay.find(q, at)
            if at < 0:
                return out
            end = at + len(q)
            if whole and ((at and hay[at - 1].isalnum()) or (end < len(hay) and hay[end].isalnum())):
                at += 1
                continue
            sel = [chars[k] for k in idx[at:end] if chars[k][3] > chars[k][1]]
            out.append(dict(rects=merge_rects([c[1:] for c in sel]),
                            before=hay[max(0, at - 30):at], hit=hay[at:end], after=hay[end:end + 40]))
            at = end


def page_geom(page, size):
    x0, y0, x1, y1 = _box(page)
    return geom.inv({0: (1, 0, 0, -1, x0, y1), 90: (0, 1, 1, 0, x0, y0),
                     180: (-1, 0, 0, 1, x1, y0), 270: (0, -1, -1, 0, x1, y1)}[page.get_rotation()])


def _box(page):
    media = geom.norm(page.get_mediabox())
    crop = page.get_cropbox()
    return geom.intersect(geom.norm(crop), media) or media if crop else media


def fold(ch, case):
    """Search ignores Arabic vowel marks, tatweel, joined forms and alef variants."""
    out = []
    for c in ud.normalize("NFKC", ch):
        if ud.category(c) in ("Mn", "Cf") or c == "\u0640":
            continue
        c = {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}.get(c, c)
        out.append(c if case else c.casefold())
    return "".join(out)


def clean(s):
    """Presentation forms back to ordinary letters, so copied Arabic is normal text."""
    return "".join(ud.normalize("NFKC", c) if "\ufb00" <= c <= "\ufeff" else c for c in s)


def merge_rects(rects):
    out = []
    for r in rects:
        if out:
            p = out[-1]
            h = min(p[3] - p[1], r[3] - r[1])
            same = min(p[3], r[3]) - max(p[1], r[1]) > 0.5 * h
            gap = max(r[0] - p[2], p[0] - r[2])
            if same and gap < 1.2 * max(h, 1):
                out[-1] = geom.union([p, r])
                continue
        out.append(tuple(r))
    return [[round(v, 2) for v in r] for r in out]
