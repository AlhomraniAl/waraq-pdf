"""Reading and rewriting page content streams.

This is what makes edits real: glyphs, images and vector paths are taken out of the
page's instructions rather than being covered up.
"""
import io
import re
from decimal import Decimal

import cv2
import numpy as np
import pikepdf
from pikepdf import Array, Dictionary, Name, Operator
from PIL import Image

from . import geom, typeset

Inst = pikepdf.ContentStreamInstruction


def op(operands, name):
    return Inst(operands, Operator(name))


def nums(m):
    return [Decimal("%.6f" % v) for v in m]


# --------------------------------------------------------------------------- fonts

class FontMetrics:
    """Decodes shown strings into (byte_length, width_em, is_space)."""

    def __init__(self, font):
        self.sub = str(font.get("/Subtype", ""))
        self.exact = True
        self.asc, self.desc = 0.8, -0.22
        self.scale = 0.001
        if self.sub == "/Type0":
            self._type0(font)
        else:
            self.first = int(font.get("/FirstChar", 0))
            self.widths = [float(w) for w in font.get("/Widths", [])]
            fd = font.get("/FontDescriptor")
            self.missing = float(fd.get("/MissingWidth", 0)) if fd is not None else 0
            if self.sub == "/Type3":
                fm = [float(v) for v in font.get("/FontMatrix", [0.001, 0, 0, 0.001, 0, 0])]
                self.scale = fm[0]
            elif not self.widths:
                self._standard14(font)

    def _standard14(self, font):
        from reportlab.pdfbase import pdfmetrics
        base = str(font.get("/BaseFont", "/Helvetica"))[1:]
        low = base.lower()
        bold, it = "bold" in low, "italic" in low or "oblique" in low
        if "times" in low:
            n = "Times-" + ("BoldItalic" if bold and it else "Bold" if bold else "Italic" if it else "Roman")
        elif "courier" in low:
            n = "Courier"
        elif "symbol" in low:
            n = "Symbol"
        elif "dingbat" in low:
            n = "ZapfDingbats"
        else:
            n = "Helvetica" + ("-Bold" if bold else "")
        self.first = 0
        self.widths = list(pdfmetrics.getFont(n).widths)

    def _type0(self, font):
        self.ranges = None
        self.cidmap = None
        enc = font.get("/Encoding")
        if isinstance(enc, pikepdf.Stream):
            self._cmap(enc.read_bytes().decode("latin-1"))
        elif str(enc) not in ("/Identity-H", "/Identity-V"):
            self.exact = False
        if str(enc).endswith("-V"):
            self.exact = False
        d = font.DescendantFonts[0]
        self.dw = float(d.get("/DW", 1000))
        self.w = {}
        w = list(d.get("/W", []))
        i = 0
        while i < len(w) - 1:
            c = int(w[i])
            if isinstance(w[i + 1], Array):
                for k, v in enumerate(w[i + 1]):
                    self.w[c + k] = float(v)
                i += 2
            else:
                if i + 2 >= len(w):
                    break
                for k in range(c, min(int(w[i + 1]), c + 70000) + 1):
                    self.w[k] = float(w[i + 2])
                i += 3

    def _cmap(self, s):
        self.ranges = []
        for blk in re.findall(r"begincodespacerange(.*?)endcodespacerange", s, re.S):
            for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
                self.ranges.append((len(a) // 2, int(a, 16), int(b, 16)))
        self.cidmap = []
        for blk in re.findall(r"begincidrange(.*?)endcidrange", s, re.S):
            for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\d+)", blk):
                self.cidmap.append((int(a, 16), int(b, 16), int(c)))
        for blk in re.findall(r"begincidchar(.*?)endcidchar", s, re.S):
            for a, c in re.findall(r"<([0-9A-Fa-f]+)>\s*(\d+)", blk):
                self.cidmap.append((int(a, 16), int(a, 16), int(c)))

    def glyphs(self, raw):
        if self.sub != "/Type0":
            for b in raw:
                k = b - self.first
                w = self.widths[k] if 0 <= k < len(self.widths) else self.missing
                yield 1, w * self.scale, b == 32
            return
        i = 0
        while i < len(raw):
            n = 2
            if self.ranges:
                for ln, lo, hi in self.ranges:
                    v = int.from_bytes(raw[i:i + ln], "big")
                    if lo <= v <= hi:
                        n = ln
                        break
            code = int.from_bytes(raw[i:i + n], "big")
            cid = code
            if self.cidmap:
                for lo, hi, c in self.cidmap:
                    if lo <= code <= hi:
                        cid = c + code - lo
                        break
            yield n, self.w.get(cid, self.dw) / 1000, n == 1 and code == 32
            i += n


# --------------------------------------------------------------------- interpreter

class Editor:
    """Walks a content stream, optionally rewriting it.

    rects        user-space rectangles whose content is to be removed
    text_only    remove only glyphs (used when existing text is edited)
    image_hook   called as hook(index, name, xobject, ctm) for each top-level image;
                 returns None to keep it, or a list of replacement instructions
    """

    def __init__(self, pdf, rects=(), text_only=False, image_hook=None):
        self.pdf = pdf
        self.rects = [geom.norm(r) for r in rects]
        self.text_only = text_only
        self.hook = image_hook
        self.images = 0
        self.removed = 0
        self.unsafe = False         # something in the area could not be removed precisely
        self.metrics = {}
        self.cache = {}

    def page(self, page):
        res = geom.inherited(page.obj, "/Resources")
        if res is None:
            res = Dictionary()
        page.obj.Resources = res = clone_resources(self.pdf, res)
        out = self.run(page, res, geom.IDENT, 0)
        prune(res, out)
        page.obj.Contents = self.pdf.make_stream(pikepdf.unparse_content_stream(out))
        return out

    def scan(self, page):
        """Only visit images; the page is left untouched."""
        res = geom.inherited(page.obj, "/Resources")
        self.run(page, res if res is not None else Dictionary(), geom.IDENT, 0)

    # -- helpers

    def _hits(self, box):
        return [r for r in self.rects if geom.intersect(r, box)]

    def _glyph_hit(self, m, w, fm):
        if not self.rects:
            return False
        if self.text_only:
            cx, cy = geom.pt(m, w / 2, 0.28)
            return any(r[0] <= cx <= r[2] and r[1] <= cy <= r[3] for r in self.rects)
        b = geom.rect(m, (0, fm.desc if fm else -0.2, max(w, 0.05), fm.asc if fm else 0.8))
        bw, bh = max(b[2] - b[0], 1e-6), max(b[3] - b[1], 1e-6)
        for r in self.rects:
            x = geom.intersect(b, r)
            if x and (x[2] - x[0]) / bw > 0.12 and (x[3] - x[1]) / bh > 0.2:
                return True
        return False

    def _font(self, res, name):
        try:
            f = res["/Font"][name]
        except Exception:
            return None
        key = f.objgen if f.is_indirect else id(f)
        if key not in self.metrics:
            try:
                self.metrics[key] = FontMetrics(f)
            except Exception:
                self.metrics[key] = None
        return self.metrics[key]

    # -- main loop

    def run(self, stream, res, ctm, depth):
        out = []
        st = dict(ctm=ctm, tc=0.0, tw=0.0, tz=1.0, tl=0.0, ts=0.0, fs=0.0, font=None)
        stack = []
        tm = tlm = geom.IDENT
        path, pts, clip = [], [], False

        def show(items):
            """items: list of bytes / numbers. Emits a rewritten TJ."""
            nonlocal tm
            fm, fs = st["font"], st["fs"]
            new, changed = [], False
            for it in items:
                if not isinstance(it, bytes):
                    tm = geom.mul((1, 0, 0, 1, -float(it) / 1000 * fs * st["tz"], 0), tm)
                    new.append(it)
                    continue
                if fm is None:
                    if self.rects:
                        self.unsafe = True
                    new.append(it)
                    continue
                if not fm.exact and self.rects:
                    self.unsafe = True
                pos, keep = 0, bytearray()
                for n, w, space in fm.glyphs(it):
                    adv = w * fs + st["tc"] + (st["tw"] if space else 0)
                    m = geom.mul((fs * st["tz"], 0, 0, fs, 0, st["ts"]), geom.mul(tm, st["ctm"]))
                    if self._glyph_hit(m, w, fm):
                        if keep:
                            new.append(bytes(keep))
                            keep = bytearray()
                        if fs:
                            new.append(-adv * 1000 / fs)
                        changed = True
                        self.removed += 1
                    else:
                        keep += it[pos:pos + n]
                    pos += n
                    tm = geom.mul((1, 0, 0, 1, adv * st["tz"], 0), tm)
                if keep:
                    new.append(bytes(keep))
            return new if changed else None

        def tj(new):
            return op([Array([pikepdf.String(x) if isinstance(x, bytes) else Decimal("%.4f" % float(x))
                              for x in new])], "TJ")

        for ins in pikepdf.parse_content_stream(stream):
            if isinstance(ins, pikepdf.ContentStreamInlineImage):
                box = geom.rect(st["ctm"], (0, 0, 1, 1))
                if self.rects and not self.text_only and self._hits(box):
                    self.removed += 1
                    continue
                out.append(ins)
                continue
            a, o = ins.operands, str(ins.operator)
            if o == "q":
                stack.append(dict(st))
            elif o == "Q":
                if stack:
                    st = stack.pop()
                else:
                    continue                      # unbalanced Q would undo our wrapper
            elif o == "cm":
                st["ctm"] = geom.mul([float(v) for v in a], st["ctm"])
            elif o == "BT":
                tm = tlm = geom.IDENT
            elif o == "Tf":
                st["font"], st["fs"] = self._font(res, a[0]), float(a[1])
            elif o == "Tc":
                st["tc"] = float(a[0])
            elif o == "Tw":
                st["tw"] = float(a[0])
            elif o == "Tz":
                st["tz"] = float(a[0]) / 100
            elif o == "TL":
                st["tl"] = float(a[0])
            elif o == "Ts":
                st["ts"] = float(a[0])
            elif o == "Tm":
                tm = tlm = tuple(float(v) for v in a)
            elif o in ("Td", "TD"):
                if o == "TD":
                    st["tl"] = -float(a[1])
                tm = tlm = geom.mul((1, 0, 0, 1, float(a[0]), float(a[1])), tlm)
            elif o == "T*":
                tm = tlm = geom.mul((1, 0, 0, 1, 0, -st["tl"]), tlm)
            elif o in ("Tj", "'", '"'):
                pre = []
                if o != "Tj":
                    if o == '"':
                        st["tw"], st["tc"] = float(a[0]), float(a[1])
                        pre = [op([a[0]], "Tw"), op([a[1]], "Tc")]
                    tm = tlm = geom.mul((1, 0, 0, 1, 0, -st["tl"]), tlm)
                    pre.append(op([], "T*"))
                new = show([bytes(a[-1])])
                if new is not None:
                    out += pre + [tj(new)]
                    continue
            elif o == "TJ":
                new = show([bytes(x) if isinstance(x, pikepdf.String) else x for x in a[0]])
                if new is not None:
                    out.append(tj(new))
                    continue
            elif o == "gs" and self.rects:
                try:
                    f = res["/ExtGState"][a[0]].get("/Font")
                    if f is not None:
                        st["font"], st["fs"] = FontMetrics(f[0]), float(f[1])
                except Exception:
                    pass
            elif o == "Do":
                rep = self._xobject(a[0], res, st["ctm"], depth)
                if rep is not None:
                    out += rep
                    continue
            elif o in ("BDC", "DP") and self.rects and not self.text_only:
                p = a[1]
                if isinstance(p, Dictionary) and any(k in p for k in ("/ActualText", "/Alt", "/E")):
                    d = Dictionary({k: v for k, v in p.items() if k not in ("/ActualText", "/Alt", "/E")})
                    out.append(op([a[0], d], o))
                    continue
            elif self.rects and not self.text_only:
                if o in ("m", "l", "c", "v", "y", "h", "re"):
                    v = [float(x) for x in a]
                    if o == "re":
                        x, y, w, h = v
                        pts += geom.corners(st["ctm"], (x, y, x + w, y + h))
                    else:
                        pts += [geom.pt(st["ctm"], v[i], v[i + 1]) for i in range(0, len(v), 2)]
                    path.append(ins)
                    continue
                if o in ("W", "W*"):
                    clip = True
                    path.append(ins)
                    continue
                if o in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                    if o != "n" and pts and not clip:
                        b = geom.bbox(pts)
                        b = (b[0] - .01, b[1] - .01, b[2] + .01, b[3] + .01)
                        hits = self._hits(b)
                        if any(r[0] - 1 <= b[0] and r[1] - 1 <= b[1] and r[2] + 1 >= b[2] and r[3] + 1 >= b[3]
                               for r in hits):
                            path, pts, clip = [], [], False
                            self.removed += 1
                            continue
                        if hits and len(path) > 12:     # maybe text drawn as outlines
                            self.unsafe = True
                    out += path
                    path, pts, clip = [], [], False
            out.append(ins)
        out += path
        out += [op([], "Q")] * len(stack)
        return out

    def _xobject(self, name, res, ctm, depth):
        try:
            xo = res["/XObject"][name]
        except Exception:
            return None
        kind = str(xo.get("/Subtype", ""))
        if kind == "/Image":
            if depth == 0:
                i = self.images
                self.images += 1
                if self.hook:
                    return self.hook(i, name, xo, ctm)
            if not self.rects or self.text_only:
                return None
            hits = self._hits(geom.rect(ctm, (0, 0, 1, 1)))
            if not hits:
                return None
            self.removed += 1
            new = blackout(self.pdf, xo, ctm, hits)
            if new is None:
                return []                          # undecodable: drop the whole image
            return [op([add_xobject(res, new)], "Do")]
        if kind == "/Form" and self.rects and depth < 12:
            m = geom.mul([float(v) for v in xo.get("/Matrix", geom.IDENT)], ctm)
            if "/BBox" in xo and not self._hits(geom.rect(m, geom.norm([float(v) for v in xo.BBox]))):
                return None
            fres = clone_resources(self.pdf, xo.get("/Resources") or res)
            before = self.removed
            body = self.run(xo, fres, m, depth + 1)
            if self.removed == before:
                return None
            prune(fres, body)
            new = self.pdf.make_stream(pikepdf.unparse_content_stream(body))
            for k, v in xo.items():
                if k not in ("/Length", "/Filter", "/DecodeParms", "/Resources", "/PieceInfo"):
                    new[k] = v
            new.Resources = fres
            return [op([add_xobject(res, new)], "Do")]
        return None


# --------------------------------------------------------------------------- helpers

def clone_resources(pdf, res):
    """Copy a resource dictionary so edits do not leak into other pages."""
    new = Dictionary(dict(res.items()))
    for k in ("/XObject", "/Font", "/ExtGState"):
        if k in new:
            new[k] = Dictionary(dict(new[k].items()))
    return new


def prune(res, instructions):
    """Forget images and forms that are no longer drawn; otherwise the originals stay in the file."""
    if "/XObject" in res:
        used = {str(i.operands[0]) for i in instructions if str(i.operator) == "Do"}
        for k in [k for k in res["/XObject"].keys() if k not in used]:
            del res["/XObject"][k]


def add_resource(res, cat, prefix, obj):
    if cat not in res:
        res[cat] = Dictionary()
    d = res[cat]
    i = len(d.keys())
    while f"/{prefix}{i}" in d:
        i += 1
    d[f"/{prefix}{i}"] = obj
    return Name(f"/{prefix}{i}")


def add_xobject(res, obj):
    return add_resource(res, "/XObject", "WX", obj)


def pil_from(xo):
    im = pikepdf.PdfImage(xo).as_pil_image()
    if im.mode in ("P", "CMYK", "LA", "RGBA", "I;16", "I", "F"):
        im = im.convert("RGB")
    return im


def image_stream(pdf, im, quality=None, smask=None):
    """Create an image XObject. quality=None keeps it lossless."""
    alpha = None
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
        im = im.convert("RGB")
        if alpha.getextrema()[0] == 255:
            alpha = None
    if im.mode not in ("RGB", "L", "1"):
        im = im.convert("RGB")
    if quality:
        if im.mode == "1":
            im = im.convert("L")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        s = pdf.make_stream(buf.getvalue(), Filter=Name.DCTDecode)
    else:
        s = pdf.make_stream(im.tobytes())
    s.Type, s.Subtype = Name.XObject, Name.Image
    s.Width, s.Height = im.width, im.height
    s.ColorSpace = Name.DeviceRGB if im.mode == "RGB" else Name.DeviceGray
    s.BitsPerComponent = 1 if im.mode == "1" else 8
    if alpha is not None:
        s.SMask = pdf.make_indirect(image_stream(pdf, alpha))
    elif smask is not None:
        s.SMask = smask
    return pdf.make_indirect(s)


def blackout(pdf, xo, ctm, rects):
    """A copy of the image with the pixels under rects destroyed, or None."""
    try:
        if xo.get("/ImageMask", False):
            return None
        im = pil_from(xo).convert("RGB")
        arr = np.array(im)
        back = geom.inv(ctm)
        polys = []
        for r in rects:
            polys.append(np.array([(x, 1 - y) for x, y in geom.corners(back, r)]))
        h, w = arr.shape[:2]
        for p in polys:
            q = np.round(p * [w, h]).astype(np.int32)
            cv2.fillPoly(arr, [q], (0, 0, 0))
            cv2.polylines(arr, [q], True, (0, 0, 0), 3)
        jpeg = "/DCTDecode" in str(xo.get("/Filter", ""))
        new = image_stream(pdf, Image.fromarray(arr), 92 if jpeg else None)
        sm = xo.get("/SMask")
        if sm is not None:
            m = np.array(pikepdf.PdfImage(sm).as_pil_image().convert("L"))
            for p in polys:
                cv2.fillPoly(m, [np.round(p * [m.shape[1], m.shape[0]]).astype(np.int32)], 255)
            new.SMask = image_stream(pdf, Image.fromarray(m))
        return new
    except Exception:
        return None


def streams_of(page):
    """The page's content as a list; PDF allows none, a single stream or an array."""
    c = page.obj.get("/Contents")
    return [] if c is None else list(c) if isinstance(c, Array) else [c]


def isolate(pdf, page):
    """Make the page's resources private and its graphics state balanced."""
    res = geom.inherited(page.obj, "/Resources")
    page.obj.Resources = clone_resources(pdf, res if res is not None else Dictionary())
    if page.obj.get("/WaraqBalanced", False):
        return page.obj.Resources
    streams = streams_of(page)
    depth = low = 0
    if streams:
        try:
            for ins in pikepdf.parse_content_stream(page, "q Q"):
                o = str(ins.operator)
                depth += (o == "q") - (o == "Q")
                low = min(low, depth)
        except Exception:
            pass
    head = pdf.make_stream(b"q\n" * (1 - low))
    tail = pdf.make_stream(b"\n" + b"Q\n" * (1 + max(depth - low, 0)))
    page.obj.Contents = Array([head, *streams, tail])
    page.obj.WaraqBalanced = True
    return page.obj.Resources


def draw_on_page(pdf, page, body, fonts=None, gs=None, matrix=None, under=False, xobjects=None):
    """Add content drawn in display space to the page."""
    res = isolate(pdf, page)
    for local, f in (fonts or {}).items():
        new = add_resource(res, "/Font", "WF", f)
        body = re.sub(rb"/%s(?=\s)" % local.encode(), b"/@@" + str(new)[1:].encode(), body)
    for local, x in (xobjects or {}).items():
        new = add_xobject(res, x)
        body = re.sub(rb"/%s(?=\s)" % local.encode(), b"/@@" + str(new)[1:].encode(), body)
    body = body.replace(b"/@@", b"/")
    m = matrix or geom.PageGeom(page).d2u
    pre = ("q %s cm " % " ".join("%.6f" % v for v in m)).encode()
    if gs is not None:
        pre += str(add_resource(res, "/ExtGState", "WG", gs)).encode() + b" gs "
    s = pdf.make_stream(pre + b"\n" + body + b"\nQ\n")
    arr = streams_of(page)
    page.obj.Contents = Array([s, *arr] if under else [*arr, s])


def opacity(value, blend=None):
    d = Dictionary(Type=Name.ExtGState, ca=value, CA=value)
    if blend:
        d.BM = Name("/" + blend)
    return d


# --------------------------------------------------------------------- image editing

def list_images(pdf, page):
    """Top-level images with their placement as a display-space matrix."""
    g = geom.PageGeom(page)
    found = []

    def hook(i, name, xo, ctm):
        m = geom.mul(ctm, g.u2d)
        found.append(dict(index=i, matrix=[round(v, 4) for v in m],
                          rect=[round(v, 3) for v in geom.rect(m, (0, 0, 1, 1))],
                          width=int(xo.get("/Width", 0)), height=int(xo.get("/Height", 0))))
        return None
    Editor(pdf, image_hook=hook).scan(page)
    return found


def edit_image(pdf, page, index, action, matrix=None, rect=None, image=None):
    """action: transform (matrix is a display-space map) | delete | replace | crop."""
    g = geom.PageGeom(page)
    ed = Editor(pdf)
    done = []

    def hook(i, name, xo, ctm):
        if i != index:
            return None
        done.append(1)
        if action == "delete":
            return []
        res = page.obj.Resources
        if action == "transform":
            target = geom.mul(ctm, geom.mul(g.u2d, geom.mul(matrix, g.d2u)))
            use = name
        elif action == "replace":
            target, use = ctm, add_xobject(res, image_stream(pdf, image, *_enc(image)))
        else:
            box = geom.intersect(geom.rect(geom.mul(g.d2u, geom.inv(ctm)), rect), (0, 0, 1, 1))
            if not box:
                return None
            im = pil_from(xo)
            sm = xo.get("/SMask")
            if sm is not None:
                im = im.convert("RGB")
                im.putalpha(pikepdf.PdfImage(sm).as_pil_image().convert("L").resize(im.size))
            w, h = im.size
            px = (round(box[0] * w), round((1 - box[3]) * h), round(box[2] * w), round((1 - box[1]) * h))
            if px[2] - px[0] < 1 or px[3] - px[1] < 1:
                return None
            jpeg = "/DCTDecode" in str(xo.get("/Filter", "")) and sm is None
            use = add_xobject(res, image_stream(pdf, im.crop(px), 95 if jpeg else None))
            target = geom.mul((box[2] - box[0], 0, 0, box[3] - box[1], box[0], box[1]), ctm)
        return [op([], "q"), op(nums(geom.mul(target, geom.inv(ctm))), "cm"), op([use], "Do"), op([], "Q")]
    ed.hook = hook
    ed.page(page)
    return bool(done)


def _enc(im):
    """JPEG sources stay JPEG at high quality, everything else stays lossless."""
    return (95 if getattr(im, "format", None) == "JPEG" else None,)


def insert_image(pdf, page, image, rect):
    x0, y0, x1, y1 = rect
    xo = image_stream(pdf, image, *_enc(image))
    draw_on_page(pdf, page, b"q %.3f 0 0 %.3f %.3f %.3f cm /IM Do Q" % (x1 - x0, y0 - y1, x0, y1),
                 xobjects={"IM": xo})


def write_text(pdf, page, text, style, x, y, width=None, invisible=False):
    st = style if isinstance(style, typeset.Style) else typeset.Style.of(style)
    blk = typeset.TextBlock(text, st, width)
    body, fonts = blk.draw(pdf, x, y, invisible=invisible)
    draw_on_page(pdf, page, body, fonts)
    return blk
