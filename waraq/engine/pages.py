"""Page organisation, bookmarks, and page furniture (numbers, headers, watermarks)."""
import copy
import datetime

import pikepdf
from pikepdf import Array, Dictionary, Name, OutlineItem

from . import PdfError, content, geom, typeset


def parse_ranges(text, count):
    """'1-3, 7, 10-' -> [0, 1, 2, 6, 9, ...]"""
    if not text or text.strip().lower() == "all":
        return list(range(count))
    out = []
    for part in text.replace("،", ",").replace("–", "-").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                a, b = int(a or 1), int(b or count)
            else:
                a = b = int(part)
        except ValueError:
            raise PdfError(f"'{part}' is not a page range. Use a form such as 1-3, 7.")
        if a < 1 or b > count or a > b:
            raise PdfError(f"'{part}' is outside this document, which has {count} pages.")
        out += range(a - 1, b)
    if not out:
        raise PdfError("No pages were selected.")
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------------ bookmarks

def page_index(pdf):
    return {p.obj.objgen: i for i, p in enumerate(pdf.pages)}


def _dest_page(pdf, dest, names):
    if isinstance(dest, (pikepdf.String, pikepdf.Name)):
        dest = names.get(str(dest))
    if isinstance(dest, Dictionary) and "/D" in dest:
        dest = dest.D
    return dest if isinstance(dest, Array) and len(dest) else None


def _names(pdf):
    out = {}
    d = pdf.Root.get("/Dests")
    if d is not None:
        out.update({k: v for k, v in d.items()})

    def walk(n, depth=0):
        if depth > 30:
            return
        a = n.get("/Names")
        for i in range(0, len(a or []) - 1, 2):
            out[str(a[i])] = a[i + 1]
        for k in n.get("/Kids", []):
            walk(k, depth + 1)
    try:
        walk(pdf.Root.Names.Dests)
    except (AttributeError, KeyError):
        pass
    return out


def outline(pdf):
    """Bookmark tree: [{title, page, top, open, kids}], page None when it has no target here."""
    idx, names = page_index(pdf), _names(pdf)

    def conv(items, depth):
        out = []
        for it in items:
            d = it.destination
            if d is None and it.action is not None and it.action.get("/S") == Name.GoTo:
                d = it.action.get("/D")
            d = _dest_page(pdf, d, names)
            page = top = None
            if d is not None and isinstance(d[0], Dictionary):
                page = idx.get(d[0].objgen)
                try:
                    if page is not None and str(d[1]) == "/XYZ" and len(d) > 3:
                        g = geom.PageGeom(pdf.pages[page])
                        top = geom.pt(g.u2d, float(d[2] or 0), float(d[3]))[1]
                except Exception:
                    top = None
            elif d is not None and isinstance(d[0], int):
                page = int(d[0])
            out.append(dict(title=it.title, page=page, top=top, open=not it.is_closed,
                            kids=conv(it.children, depth + 1) if depth < 20 else []))
        return out
    try:
        with pdf.open_outline() as ol:
            return conv(ol.root, 0)
    except Exception:
        return []


def set_outline(pdf, tree):
    pages = pdf.pages

    def conv(nodes):
        out = []
        for n in nodes:
            it = OutlineItem(n["title"] or "Untitled")
            p = n.get("page")
            if p is not None and 0 <= p < len(pages):
                g = geom.PageGeom(pages[p])
                x, y = geom.pt(g.d2u, 0, max(0, n.get("top") or 0))
                it.destination = Array([pages[p].obj, Name.XYZ, round(x, 2), round(y, 2), 0])
            it.is_closed = not n.get("open", True)
            it.children.extend(conv(n.get("kids") or []))
            out.append(it)
        return out
    if "/Outlines" in pdf.Root:
        del pdf.Root["/Outlines"]
    if tree:
        with pdf.open_outline() as ol:
            ol.root.extend(conv(tree))


def _remap(tree, mp):
    out = []
    for n in tree:
        kids = _remap(n["kids"], mp)
        p = mp.get(n["page"]) if n["page"] is not None else None
        if p is None and not kids:
            continue
        out.append({**n, "page": p, "kids": kids})
    return out


# ----------------------------------------------------------------------- page editing

def _order(pdf, order, tree):
    """Rearrange to `order` (old indexes, unique); pages left out are really removed."""
    objs = [pdf.pages[i] for i in range(len(pdf.pages))]
    gone = [objs[i] for i in range(len(objs)) if i not in set(order)]
    new = [objs[i] for i in order]
    del pdf.pages[:]
    for p in new:
        pdf.pages.append(p)
    dead = set()
    for p in gone:
        dead.add(p.obj.objgen)
        for k in list(p.obj.keys()):          # links elsewhere may still reference it
            if k not in ("/Type", "/Parent", "/MediaBox"):
                del p.obj[k]
    if dead:
        for p in pdf.pages:
            an = p.obj.get("/Annots")
            for i in range(len(an or []) - 1, -1, -1):
                try:
                    d = an[i].get("/Dest") or an[i].A.get("/D")
                    if isinstance(d, Array) and d[0].objgen in dead:
                        del an[i]
                except Exception:
                    continue
    set_outline(pdf, _remap(tree, {o: n for n, o in enumerate(order)}))


def reorder(pdf, order):
    if sorted(order) != list(range(len(pdf.pages))):
        raise PdfError("The new page order is not valid.")
    _order(pdf, order, outline(pdf))


def delete(pdf, idx):
    idx = set(idx)
    left = [i for i in range(len(pdf.pages)) if i not in idx]
    if not left:
        raise PdfError("A PDF needs at least one page, so you cannot delete them all.")
    _order(pdf, left, outline(pdf))


def rotate(pdf, idx, deg):
    for i in idx:
        p = pdf.pages[i]
        p.obj.Rotate = (int(geom.inherited(p.obj, "/Rotate") or 0) + deg) % 360


def duplicate(pdf, idx):
    for i in sorted(idx, reverse=True):
        src = pdf.pages[i]
        d = Dictionary(dict(src.obj.items()))
        for k in ("/MediaBox", "/CropBox", "/Rotate", "/Resources"):
            v = geom.inherited(src.obj, k)
            if v is not None:
                d[k] = v
        if "/Parent" in d:
            del d["/Parent"]
        if "/Annots" in d:
            an = Array([])
            for a in d.Annots:
                if str(a.get("/Subtype")) in ("/Widget", "/Popup"):
                    continue
                c = Dictionary(dict(a.items()))
                for k in ("/P", "/Popup", "/StructParent"):
                    if k in c:
                        del c[k]
                an.append(pdf.make_indirect(c))
            d.Annots = an
        if "/StructParents" in d:
            del d["/StructParents"]
        pdf.pages.insert(i + 1, pikepdf.Page(pdf.make_indirect(d)))


def blank(pdf, at, n=1, size=None):
    if size is None:
        g = geom.PageGeom(pdf.pages[min(max(at - 1, 0), len(pdf.pages) - 1)])
        size = (g.w, g.h)
    for _ in range(n):
        d = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, round(size[0], 2), round(size[1], 2)]),
                       Resources=Dictionary(), Contents=pdf.make_stream(b""))
        pdf.pages.insert(at, pikepdf.Page(pdf.make_indirect(d)))


def insert_from(pdf, other, at, idx):
    n0 = at
    for i in idx:
        pdf.pages.insert(at, other.pages[i])
        at += 1
    return list(range(n0, at))


def extract(pdf, idx):
    """A new Pdf holding only these pages, with their bookmarks."""
    new = pikepdf.new()
    for i in idx:
        new.pages.append(pdf.pages[i])
    if "/Lang" in pdf.Root:
        new.Root.Lang = str(pdf.Root.Lang)
    mp = {}
    for n, o in enumerate(idx):
        mp.setdefault(o, n)
    set_outline(new, _remap(outline(pdf), mp))
    _drop_foreign_links(new)
    return new


def _drop_foreign_links(pdf):
    """Links copied from another file may drag pages that are not part of this one."""
    mine = set(page_index(pdf))
    for p in pdf.pages:
        an = p.obj.get("/Annots")
        for i in range(len(an or []) - 1, -1, -1):
            try:
                a = an[i]
                d = a.get("/Dest")
                if d is None and "/A" in a:
                    d = a.A.get("/D")
                if isinstance(d, Array) and isinstance(d[0], Dictionary) and d[0].objgen not in mine:
                    del an[i]
            except Exception:
                continue


def merge(sources, job):
    """sources: [(title, Pdf)]. Each file becomes a top-level bookmark."""
    new, tree = pikepdf.new(), []
    for n, (title, pdf) in enumerate(sources):
        job.step(n, len(sources), title)
        base = len(new.pages)
        new.pages.extend(pdf.pages)
        sub = _remap(outline(pdf), {i: i + base for i in range(len(pdf.pages))})
        tree.append(dict(title=title, page=base, top=None, open=False, kids=sub))
    set_outline(new, tree)
    _drop_foreign_links(new)
    return new


def split_plan(pdf, mode, value):
    """[(name_suffix, [page indexes])]"""
    n = len(pdf.pages)
    if mode == "every":
        k = int(value or 1)
        if k < 1:
            raise PdfError("Enter how many pages each part should have.")
        return [(f"{i + 1}-{min(i + k, n)}", list(range(i, min(i + k, n)))) for i in range(0, n, k)]
    if mode == "ranges":
        parts = [p for p in str(value).split(";") if p.strip()]
        if not parts:
            raise PdfError("Enter page ranges separated by semicolons, such as 1-3; 4-10.")
        return [(p.strip().replace(" ", ""), parse_ranges(p, n)) for p in parts]
    tops = sorted({(t["page"], t["title"]) for t in outline(pdf) if t["page"] is not None})
    if not tops:
        raise PdfError("This document has no bookmarks to split by.")
    starts = [p for p, _ in tops]
    out = [("start", list(range(0, starts[0])))] if starts[0] else []
    for i, (p, t) in enumerate(tops):
        end = tops[i + 1][0] if i + 1 < len(tops) else n
        if end > p:
            out.append((f"{len(out) + 1:02d} {t[:60]}", list(range(p, end))))
    return out


# --------------------------------------------------------------- numbers and watermarks

def furniture(pdf, idx, spec, name="", job=None):
    """spec: slots {top-left: text, ...}, style, margin, start. Tokens: {page} {pages} {date} {file}"""
    st = typeset.Style.of(spec.get("style"))
    start, margin = int(spec.get("start") or 1), float(spec.get("margin") or 28)
    total = len(idx) + start - 1
    for k, i in enumerate(idx):
        if job:
            job.step(k, len(idx))
        page = pdf.pages[i]
        g = geom.PageGeom(page)
        for slot, text in spec["slots"].items():
            if not text:
                continue
            v, h = slot.split("-")
            t = (text.replace("{page}", str(start + k)).replace("{pages}", str(total))
                 .replace("{date}", datetime.date.today().isoformat()).replace("{file}", name))
            s = copy.copy(st)
            s.align = h
            blk = typeset.TextBlock(t, s, max(20, g.w - 2 * margin))
            y = margin - blk.asc * 0.5 if v == "top" else g.h - margin - blk.height + blk.desc
            body, fonts = blk.draw(pdf, margin, max(2, y))
            content.draw_on_page(pdf, page, body, fonts)


def watermark(pdf, idx, spec, image=None, job=None):
    """spec: text | image, style, opacity, angle, under, scale"""
    import math
    gs = pdf.make_indirect(content.opacity(float(spec.get("opacity") or 0.2)))
    ang = math.radians(float(spec.get("angle") or 0))
    st = typeset.Style.of({"size": 60, "color": "#808080", **(spec.get("style") or {})})
    if image is not None:
        xo = content.image_stream(pdf, image)
        w0, h0 = image.size
        fonts = None
    else:
        st.align = "center"
        blk = typeset.TextBlock(spec["text"], st)
        body0, fonts = blk.draw(pdf, 0, 0)
        w0, h0 = blk.box_w, blk.height
    for k, i in enumerate(idx):
        if job:
            job.step(k, len(idx))
        g = geom.PageGeom(pdf.pages[i])
        c, s = math.cos(ang), math.sin(ang)
        bw, bh = abs(w0 * c) + abs(h0 * s), abs(w0 * s) + abs(h0 * c)
        fit = min(g.w * 0.92 / bw, g.h * 0.92 / bh)
        f = fit * float(spec.get("scale") or 0.6) if image is not None else min(1, fit)
        m = geom.mul((1, 0, 0, 1, -w0 / 2, -h0 / 2), geom.mul((f, 0, 0, f, 0, 0),
                     geom.mul((c, -s, s, c, 0, 0), (1, 0, 0, 1, g.w / 2, g.h / 2))))
        if image is not None:
            body, xs = b"q %.3f 0 0 %.3f 0 %.3f cm /IM Do Q" % (w0, -h0, h0), {"IM": xo}
        else:
            body, xs = body0, None
        content.draw_on_page(pdf, pdf.pages[i], body, fonts, gs, geom.mul(m, g.d2u), bool(spec.get("under")), xs)
