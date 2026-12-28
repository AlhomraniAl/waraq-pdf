"""Finding installed TrueType fonts and embedding subsets of them."""
import io
import logging
import os
import sys
import threading
from functools import lru_cache
from pathlib import Path

import pikepdf
from fontTools import subset
from fontTools.ttLib import TTCollection, TTFont
from pikepdf import Array, Dictionary, Name

from . import PdfError

# Order in which other fonts are tried when the chosen one lacks a character.
FALLBACKS = ["Segoe UI", "Arial", "Tahoma", "Times New Roman", "DejaVu Sans", "Liberation Sans",
             "Microsoft YaHei", "Malgun Gothic", "Yu Gothic", "Nirmala UI", "Segoe UI Symbol"]
DEFAULTS = ["Arial", "Segoe UI", "Liberation Sans", "DejaVu Sans"]
_lock = threading.RLock()
logging.getLogger("fontTools").setLevel(logging.ERROR)


def font_dirs():
    if sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft/Windows/Fonts")
        return dirs
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".fonts"]


@lru_cache(maxsize=1)
def catalog():
    """{family: {(bold, italic): (path, index)}} for every usable TrueType font."""
    out = {}
    for d in font_dirs():
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            ext = p.suffix.lower()
            if ext not in (".ttf", ".ttc", ".otf"):
                continue
            try:
                if ext == ".ttc":
                    fonts = TTCollection(str(p), lazy=True).fonts
                else:
                    fonts = [TTFont(str(p), lazy=True)]
                for i, f in enumerate(fonts):
                    if "glyf" not in f or "OS/2" not in f or "fvar" in f:
                        continue
                    if f["OS/2"].fsType & 0x0002:        # licence forbids embedding
                        continue
                    nm = f["name"]
                    fam = nm.getDebugName(16) or nm.getDebugName(1)
                    style = (nm.getDebugName(17) or nm.getDebugName(2) or "").lower()
                    if not fam or any(s in style for s in ("light", "black", "condensed", "semi", "thin", "medium")):
                        if nm.getDebugName(16):
                            fam = nm.getDebugName(1)
                            style = (nm.getDebugName(2) or "").lower()
                    if not fam:
                        continue
                    key = ("bold" in style, "italic" in style or "oblique" in style)
                    out.setdefault(fam, {}).setdefault(key, (str(p), i if ext == ".ttc" else -1))
            except Exception:
                continue            # an unreadable font is simply not offered
    return out


def families():
    return sorted(catalog(), key=str.lower)


def default_family():
    c = catalog()
    for f in DEFAULTS:
        if f in c:
            return f
    if not c:
        raise PdfError("No usable TrueType fonts were found on this computer.")
    return next(iter(c))


def match_family(pdf_name):
    """Best installed family for a font name found in a PDF, e.g. 'ABCDEF+ArialMT'."""
    raw = pdf_name.split("+")[-1]
    key = "".join(ch for ch in raw.split(",")[0].split("-")[0].lower() if ch.isalnum())
    for junk in ("psmt", "mt", "ps", "bold", "italic", "oblique", "regular"):
        if key.endswith(junk) and len(key) > len(junk) + 2:
            key = key[:-len(junk)]
    cat = catalog()
    names = {"".join(ch for ch in f.lower() if ch.isalnum()): f for f in cat}
    if key in names:
        return names[key], True
    alias = [("helvetica", ["Arial", "Liberation Sans"]), ("arial", ["Arial", "Liberation Sans"]),
             ("times", ["Times New Roman", "Liberation Serif"]),
             ("courier", ["Courier New", "Liberation Mono"]),
             ("cambria", ["Cambria", "Times New Roman", "Liberation Serif"]),
             ("georgia", ["Georgia", "Liberation Serif"]),
             ("serif", ["Times New Roman", "Liberation Serif"]),
             ("roman", ["Times New Roman", "Liberation Serif"]),
             ("mono", ["Consolas", "Courier New", "DejaVu Sans Mono"])]
    for frag, options in alias:
        if frag in key:
            for o in options:
                if o in cat:
                    return o, False
    for k, f in names.items():
        if len(key) > 4 and (k.startswith(key) or key.startswith(k)) and len(k) > 4:
            return f, False
    return default_family(), False


class Face:
    """One loaded font file. Metrics are in 1/1000 em."""

    def __init__(self, path, index):
        self.path, self.index = path, index
        self.tt = TTFont(path, fontNumber=index, lazy=True)
        self.cmap = self.tt.getBestCmap() or {}
        self.upm = self.tt["head"].unitsPerEm
        self.hmtx = self.tt["hmtx"].metrics
        hh = self.tt["hhea"]
        self.ascent = hh.ascent * 1000 / self.upm
        self.descent = hh.descent * 1000 / self.upm
        self.ps_name = (self.tt["name"].getDebugName(6) or "Font").replace(" ", "")

    def has(self, ch):
        return ord(ch) in self.cmap

    def glyph(self, ch):
        return self.cmap.get(ord(ch), ".notdef")

    def width(self, ch):
        return self.hmtx[self.glyph(ch)][0] * 1000 / self.upm

    def gid(self, ch):
        return self.tt.getGlyphID(self.glyph(ch))


@lru_cache(maxsize=24)
def _face(path, index):
    return Face(path, index)


def get_face(family, bold=False, italic=False):
    """Returns (face, fake_bold, fake_italic)."""
    with _lock:
        cat = catalog()
        styles = cat.get(family) or cat[default_family()]
        for key, fb, fi in (((bold, italic), False, False), ((bold, False), False, italic),
                            ((False, italic), bold, False), ((False, False), bold, italic)):
            if key in styles:
                return _face(*styles[key]), fb, fi
        return _face(*next(iter(styles.values()))), False, False


def face_for_char(ch, primary, bold, italic):
    if primary[0].has(ch):
        return primary
    for fam in FALLBACKS:
        if fam in catalog():
            f = get_face(fam, bold, italic)
            if f[0].has(ch):
                return f
    return primary


def embed(pdf, face, used):
    """Embed the subset of `face` for used = {gid: source_text}. Returns the font object."""
    with _lock:
        tt = TTFont(face.path, fontNumber=face.index)
        opt = subset.Options()
        opt.retain_gids = True
        opt.notdef_outline = True
        opt.layout_features = []
        opt.name_IDs = []
        opt.hinting = False
        opt.drop_tables += ["GSUB", "GPOS", "GDEF", "DSIG", "kern", "meta", "STAT", "MATH"]
        s = subset.Subsetter(opt)
        s.populate(gids=sorted(used))
        s.subset(tt)
        buf = io.BytesIO()
        tt.save(buf)
    name = Name("/WRQAAA+" + "".join(c for c in face.ps_name if c.isalnum() or c in "-_"))
    file = pdf.make_stream(buf.getvalue())
    head = face.tt["head"]
    k = 1000 / face.upm
    desc = pdf.make_indirect(Dictionary(
        Type=Name.FontDescriptor, FontName=name, Flags=4,
        FontBBox=Array([round(v * k) for v in (head.xMin, head.yMin, head.xMax, head.yMax)]),
        ItalicAngle=0, Ascent=round(face.ascent), Descent=round(face.descent),
        CapHeight=round(face.ascent * 0.75), StemV=80, FontFile2=file))
    order = face.tt.getGlyphOrder()
    w = Array()
    for g in sorted(used):
        w.append(g)
        w.append(Array([round(face.hmtx[order[g]][0] * k, 2)]))
    cid = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=name,
        CIDSystemInfo=Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
        FontDescriptor=desc, W=w, DW=1000, CIDToGIDMap=Name.Identity))
    rows = [f"<{g:04X}> <{t.encode('utf-16-be').hex().upper()}>" for g, t in sorted(used.items()) if t]
    cm = ["/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
          "/CMapName /Adobe-Identity-UCS def /CMapType 2 def",
          "1 begincodespacerange <0000> <FFFF> endcodespacerange"]
    for i in range(0, len(rows), 100):
        part = rows[i:i + 100]
        cm += [f"{len(part)} beginbfchar", *part, "endbfchar"]
    cm.append("endcmap CMapName currentdict /CMap defineresource pop end end")
    return pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type0, BaseFont=name, Encoding=Name("/Identity-H"),
        DescendantFonts=Array([cid]), ToUnicode=pdf.make_stream("\n".join(cm).encode())))
