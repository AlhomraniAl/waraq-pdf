"""Document-wide tools: text replacement, redaction, protection, compression, metadata, repair."""
import io
import os
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name
from PIL import Image

from . import PdfError, content, geom, typeset
from .render import LOCK, Renderer

Image.MAX_IMAGE_PIXELS = 400_000_000


def open_image(path_or_bytes):
    from PIL import ImageOps
    try:
        src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes
        im = Image.open(src)
        im.load()
        fmt = im.format
        im = ImageOps.exif_transpose(im)
        im.format = fmt
        return im
    except Exception as e:
        raise PdfError("That image could not be read. Use a PNG, JPG, TIFF, BMP, GIF or WebP file.") from e


# ----------------------------------------------------------------------- edit text

def replace_text(pdf, i, rects, text, style, box, move=(0, 0)):
    """Take existing glyphs out of the page and typeset the new text in their place.

    box: (x, baseline_y_of_first_line, width or None) in display space.
    """
    page = pdf.pages[i]
    g = geom.PageGeom(page)
    ed = content.Editor(pdf, [geom.rect(g.d2u, r) for r in rects], text_only=True)
    ed.page(page)
    if not ed.removed:
        raise PdfError("This text could not be taken out of the page. It may be a scan or outlined shapes. "
                       "Use OCR for scans, or cover it with a text box that has a fill colour.")
    if text.strip():
        blk = typeset.TextBlock(text, typeset.Style.of(style), box[2])
        x, y = box[0] + move[0], box[1] - blk.asc + move[1]
        body, fonts = blk.draw(pdf, x, y)
        content.draw_on_page(pdf, page, body, fonts)
    return ed.removed


# ----------------------------------------------------------------------- redaction

def redact(pdf, areas, job, color="#000000", label="", password=None):
    """areas: {page_index: [display rects]}. Returns pages that had to become images."""
    rastered = []
    for n, (i, rects) in enumerate(sorted(areas.items())):
        job.step(n, len(areas) + 1, f"Page {i + 1}")
        page = pdf.pages[i]
        g = geom.PageGeom(page)
        user = [geom.rect(g.d2u, geom.norm(r)) for r in rects]
        try:
            ed = content.Editor(pdf, user)
            ed.page(page)
            unsafe = ed.unsafe
        except Exception:
            unsafe = True
        _strip_annots(pdf, page, user)
        _strip_page_leaks(pdf, page)
        if unsafe or _text_left(pdf, i, rects):
            _rasterise(pdf, i, rects)
            rastered.append(i)
        body = typeset.rgb_op(color, "rg") + "\n" + "\n".join(
            "%.2f %.2f %.2f %.2f re f" % (r[0], r[1], r[2] - r[0], r[3] - r[1]) for r in map(geom.norm, rects))
        content.draw_on_page(pdf, page, body.encode())
        if label:
            for r in map(geom.norm, rects):
                size = min(9, (r[3] - r[1]) * 0.7)
                if size >= 3:
                    st = typeset.Style(size=size, color="#ffffff", align="center")
                    blk = typeset.TextBlock(label, st)
                    if blk.box_w < r[2] - r[0]:
                        b, f = blk.draw(pdf, (r[0] + r[2] - blk.box_w) / 2, (r[1] + r[3] - blk.height) / 2)
                        content.draw_on_page(pdf, page, b, f)
    _strip_structure(pdf)
    pdf.remove_unreferenced_resources()           # pages may share a list that still names the original
    job.step(len(areas) + 1, len(areas) + 1, "Checking the result")
    for i, rects in areas.items():
        if not label and _text_left(pdf, i, rects):
            raise PdfError(f"Page {i + 1} still held text under a redaction, so nothing was changed.")
    return rastered


def _single(pdf, i):
    tmp = pikepdf.new()
    tmp.pages.append(pdf.pages[i])
    buf = io.BytesIO()
    tmp.save(buf)
    return buf.getvalue()


class _Mem(Renderer):
    def __init__(self, data):
        import pypdfium2 as pdfium
        from collections import OrderedDict
        self._text = OrderedDict()
        with LOCK:
            self.doc = pdfium.PdfDocument(data)
            self.count = len(self.doc)
            self.sizes = [tuple(self.doc.get_page_size(k)) for k in range(self.count)]


def _text_left(pdf, i, rects):
    r = _Mem(_single(pdf, i))
    try:
        for c in r.chars(0):
            if c[0].isspace():
                continue
            cx, cy = (c[1] + c[3]) / 2, (c[2] + c[4]) / 2
            if any(q[0] < cx < q[2] and q[1] < cy < q[3] for q in map(geom.norm, rects)):
                return True
        return False
    finally:
        r.close()


def _rasterise(pdf, i, rects, dpi=200):
    from PIL import ImageDraw
    r = _Mem(_single(pdf, i))
    im = r.image(0, dpi / 72)
    r.close()
    k = im.width / r.sizes[0][0]
    d = ImageDraw.Draw(im)
    for q in map(geom.norm, rects):
        d.rectangle([v * k for v in q], fill="black")
    page = pdf.pages[i]
    g = geom.PageGeom(page)
    links = Array([a for a in page.obj.get("/Annots", []) if str(a.get("/Subtype")) == "/Link"])
    page.obj.Resources = Dictionary()
    page.obj.Contents = pdf.make_stream(b"")
    page.obj.Annots = links
    if "/WaraqBalanced" in page.obj:
        del page.obj["/WaraqBalanced"]
    im.format = "JPEG"
    content.insert_image(pdf, page, im, (0, 0, g.w, g.h))


def _strip_annots(pdf, page, user):
    an = page.obj.get("/Annots")
    for k in range(len(an or []) - 1, -1, -1):
        try:
            r = geom.norm([float(v) for v in an[k].Rect])
        except Exception:
            r = None
        if r is None or any(geom.intersect(r, u) for u in user):
            a = an[k]
            for key in ("/V", "/DV", "/Contents", "/RC", "/AP", "/TU", "/A"):
                if key in a:
                    del a[key]
            par = a.get("/Parent")
            if par is not None and str(a.get("/Subtype")) == "/Widget":
                for key in ("/V", "/DV", "/RV"):
                    if key in par:
                        del par[key]
            del an[k]


def _strip_page_leaks(pdf, page):
    for k in ("/Thumb", "/PieceInfo", "/Metadata", "/B"):
        if k in page.obj:
            del page.obj[k]


def _strip_structure(pdf):
    """Accessibility tags can repeat page text (ActualText), so they go when content is redacted."""
    for k in ("/StructTreeRoot", "/MarkInfo"):
        if k in pdf.Root:
            del pdf.Root[k]
    try:
        if "/XFA" in pdf.Root.AcroForm:
            del pdf.Root.AcroForm["/XFA"]
    except (AttributeError, KeyError):
        pass


# ---------------------------------------------------------------------- protection

PERMS = ("print", "copy", "edit", "annotate", "forms", "assemble")


def encryption(user, owner, perms):
    p = {k: bool((perms or {}).get(k, True)) for k in PERMS}
    if not owner:
        raise PdfError("Enter an owner password. It is what lets you change these settings later.")
    if owner == user and not all(p.values()):
        raise PdfError("The two passwords must differ, otherwise the restrictions would not apply to anyone.")
    allow = pikepdf.Permissions(
        accessibility=True, extract=p["copy"], modify_annotation=p["annotate"], modify_assembly=p["assemble"],
        modify_form=p["forms"], modify_other=p["edit"], print_lowres=p["print"], print_highres=p["print"])
    return pikepdf.Encryption(owner=owner, user=user or "", R=6, allow=allow)


# --------------------------------------------------------------------- compression

PRESETS = {"light": (200, 85), "balanced": (150, 72), "small": (100, 55)}


def compress(pdf, preset, job):
    """Downsample and recompress images, drop thumbnails and private data. Text stays vector."""
    dpi, q = PRESETS[preset]
    used = {}                                    # objgen -> largest size drawn, in points
    n = len(pdf.pages)
    for i, page in enumerate(pdf.pages):
        job.step(i, n * 2, "Measuring images")

        def hook(_, name, xo, ctm):
            w = (ctm[0] ** 2 + ctm[1] ** 2) ** 0.5
            h = (ctm[2] ** 2 + ctm[3] ** 2) ** 0.5
            o = used.setdefault(xo.objgen, [0, 0])
            o[0], o[1] = max(o[0], w), max(o[1], h)
        try:
            content.Editor(pdf, image_hook=hook).scan(page)
        except Exception:
            pass
        for k in ("/Thumb", "/PieceInfo"):
            if k in page.obj:
                del page.obj[k]
    imgs = [o for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == Name.Image]
    masks = {o.SMask.objgen for o in imgs if "/SMask" in o}
    saved = 0
    for k, o in enumerate(imgs):
        job.step(n + int(k * n / max(len(imgs), 1)), n * 2, f"Image {k + 1} of {len(imgs)}")
        try:
            if o.get("/ImageMask", False) or o.objgen in masks or int(o.get("/BitsPerComponent", 8)) == 1 \
                    or "/Mask" in o or "/JBIG2Decode" in str(o.get("/Filter", "")):
                continue
            size = len(o.read_raw_bytes())
            if size < 6000:
                continue
            im = content.pil_from(o)
            f = 1.0
            if o.objgen in used and used[o.objgen][0] > 1:
                f = min(1, dpi / 72 * used[o.objgen][0] / im.width)
            elif max(im.size) > dpi * 14:
                f = dpi * 14 / max(im.size)
            if f < 0.85:
                im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
            if buf.tell() > size * 0.92:
                continue
            for key in ("/DecodeParms", "/Decode", "/Intent"):
                if key in o:
                    del o[key]
            o.write(buf.getvalue(), filter=Name.DCTDecode)
            o.Width, o.Height, o.BitsPerComponent = im.width, im.height, 8
            o.ColorSpace = Name.DeviceRGB if im.mode == "RGB" else Name.DeviceGray
            saved += size - buf.tell()
        except (Exception,) as e:
            if type(e).__name__ == "Cancelled":
                raise
            continue                              # leave any image we cannot decode as it was
    if "/PieceInfo" in pdf.Root:
        del pdf.Root["/PieceInfo"]
    pdf.remove_unreferenced_resources()
    return saved


OPTIMISE = dict(object_stream_mode=pikepdf.ObjectStreamMode.generate, recompress_flate=True, compress_streams=True)


# ------------------------------------------------------------------------ metadata

META = {"title": "/Title", "author": "/Author", "subject": "/Subject", "keywords": "/Keywords"}
XMP = {"title": "dc:title", "subject": "dc:description", "keywords": "pdf:Keywords"}


def get_metadata(pdf):
    info = pdf.docinfo
    d = {k: str(info.get(v, "")) for k, v in META.items()}
    d.update(creator=str(info.get("/Creator", "")), producer=str(info.get("/Producer", "")),
             created=str(info.get("/CreationDate", "")), modified=str(info.get("/ModDate", "")),
             version=str(pdf.pdf_version), pages=len(pdf.pages), xmp="/Metadata" in pdf.Root)
    return d


def set_metadata(pdf, values):
    for k, v in META.items():
        if k in values:
            if values[k]:
                pdf.docinfo[v] = pikepdf.String(values[k])
            elif v in pdf.docinfo:
                del pdf.docinfo[v]
    with pdf.open_metadata(set_pikepdf_as_editor=False) as m:
        for k, x in XMP.items():
            if k in values:
                if values[k]:
                    m[x] = values[k]
                elif x in m:
                    del m[x]
        if "author" in values:
            if values["author"]:
                m["dc:creator"] = [values["author"]]
            elif "dc:creator" in m:
                del m["dc:creator"]


def remove_metadata(pdf):
    if "/Info" in pdf.trailer:
        del pdf.trailer["/Info"]
    for o in [pdf.Root, *[p.obj for p in pdf.pages]]:
        for k in ("/Metadata", "/PieceInfo", "/LastModified"):
            if k in o:
                del o[k]
    for o in pdf.objects:
        if isinstance(o, pikepdf.Stream) and "/Metadata" in o:
            del o["/Metadata"]


# --------------------------------------------------------------------- attachments

def attachments(pdf):
    out = []
    for name, spec in pdf.attachments.items():
        try:
            size = len(spec.get_file().read_bytes())
        except Exception:
            size = None
        out.append(dict(name=name, file=spec.filename or name, size=size, description=spec.description or ""))
    return out


def attach(pdf, path):
    p = Path(path)
    pdf.attachments[p.name] = pikepdf.AttachedFileSpec.from_filepath(pdf, p)


# -------------------------------------------------------------------------- repair

def repair(src, dst, password=None):
    """Rebuild a damaged file. Returns (pages recovered, list of notes)."""
    notes = []
    from .document import atomic_write
    try:
        with pikepdf.open(src, password=password or "", attempt_recovery=True) as pdf:
            n = len(pdf.pages)
            if not n:
                raise PdfError("empty")
            bad = 0
            for p in list(pdf.pages):
                try:
                    for _ in pikepdf.parse_content_stream(p):
                        break
                except Exception:
                    bad += 1
            notes += [str(w) for w in pdf.get_warnings()][:20]
            if bad:
                notes.append(f"{bad} page(s) contain unreadable content.")
            atomic_write(dst, lambda t: pdf.save(t, object_stream_mode=pikepdf.ObjectStreamMode.disable))
            return n, notes
    except pikepdf.PasswordError:
        raise
    except Exception as first:
        notes.append(f"Structure recovery failed: {first}")
    import pypdfium2 as pdfium
    with LOCK:
        try:
            doc = pdfium.PdfDocument(str(src), password=password)
            n = len(doc)
            if n:
                atomic_write(dst, lambda t: doc.save(t))
                doc.close()
                notes.append("Recovered with the second engine.")
                return n, notes
        except Exception:
            pass
    raise PdfError("No pages could be recovered from this file.")


def disk_size(p):
    return os.path.getsize(p)
