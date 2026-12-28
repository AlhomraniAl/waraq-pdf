"""Standard PDF annotations with their own appearance, so every viewer shows them the same."""
import datetime
import math
import uuid

import pikepdf
from pikepdf import Array, Dictionary, Name, String

from . import PdfError, content, geom, typeset
from .typeset import Style, rgb, rgb_op

MARKUP = {"highlight": "/Highlight", "underline": "/Underline", "strikeout": "/StrikeOut"}
KINDS = {"/Highlight": "highlight", "/Underline": "underline", "/StrikeOut": "strikeout", "/Ink": "ink",
         "/Square": "rect", "/Circle": "ellipse", "/Line": "line", "/Text": "note", "/FreeText": "text",
         "/Stamp": "stamp", "/Squiggly": "underline", "/Polygon": "polygon", "/PolyLine": "polyline",
         "/Redact": "redact", "/Caret": "caret"}


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("D:%Y%m%d%H%M%S+00'00'")


def _flat(points):
    return Array([round(float(v), 3) for p in points for v in p])


def _form(pdf, g, rect, body, fonts=None, gs=None, xobjects=None):
    """Appearance stream whose content is written in display space."""
    x0, y0, x1, y1 = rect
    res = Dictionary()
    if fonts:
        res.Font = Dictionary({f"/{k}": v for k, v in fonts.items()})
    if xobjects:
        res.XObject = Dictionary({f"/{k}": v for k, v in xobjects.items()})
    if gs is not None:
        res.ExtGState = Dictionary(G0=gs)
        body = b"/G0 gs\n" + body
    a, b, c, d, _, _ = g.d2u
    return pdf.make_indirect(pdf.make_stream(
        body, Type=Name.XObject, Subtype=Name.Form, Resources=res,
        BBox=Array([round(v, 3) for v in (x0, y0, x1, y1)]), Matrix=Array([a, b, c, d, 0, 0])))


def _pad(rect, p):
    return (rect[0] - p, rect[1] - p, rect[2] + p, rect[3] + p)


def _smooth(points):
    """Catmull-Rom through the points, as PDF curve operators."""
    if len(points) == 1:
        x, y = points[0]
        return f"{x:.2f} {y:.2f} m {x + .01:.2f} {y:.2f} l"
    out = [f"{points[0][0]:.2f} {points[0][1]:.2f} m"]
    n = len(points)
    for i in range(n - 1):
        p0, p1, p2, p3 = points[max(i - 1, 0)], points[i], points[i + 1], points[min(i + 2, n - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append("%.2f %.2f %.2f %.2f %.2f %.2f c" % (*c1, *c2, *p2))
    return " ".join(out)


def _ellipse(r):
    x0, y0, x1, y1 = r
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    k = 0.5523
    return ("%.2f %.2f m %.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c "
            "%.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c h") % (
        x1, cy, x1, cy + k * ry, cx + k * rx, y1, cx, y1, cx - k * rx, y1, x0, cy + k * ry, x0, cy,
        x0, cy - k * ry, cx - k * rx, y0, cx, y0, cx + k * rx, y0, x1, cy - k * ry, x1, cy)


def _arrow(tip, tail, w):
    ang = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    size = 6 + w * 2.5
    p = [(tip[0] - size * math.cos(ang + s), tip[1] - size * math.sin(ang + s)) for s in (0.42, -0.42)]
    return "%.2f %.2f m %.2f %.2f l %.2f %.2f l h f" % (*tip, *p[0], *p[1]), p


def build(pdf, page, spec):
    """Create an annotation dictionary from a UI description in display space.

    spec: kind, color, width, opacity, fill, rects / strokes / rect / points, text, style, callout
    """
    g = geom.PageGeom(page)
    kind = spec["kind"]
    color = spec.get("color") or "#f5c400"
    w = float(spec.get("width") or 1.5)
    op = max(0.05, min(1.0, float(spec.get("opacity") or 1)))
    a = Dictionary(Type=Name.Annot, F=4, NM=String(spec.get("nm") or uuid.uuid4().hex), M=String(_now()),
                   T=String(spec.get("author") or ""), Contents=String(spec.get("contents") or ""), CA=op,
                   C=Array([round(v, 4) for v in rgb(color)]))
    a.CreationDate = a.M
    fonts = xobjects = None
    gs = content.opacity(op)

    if kind in MARKUP:
        rects = [geom.norm(r) for r in spec["rects"]]
        if not rects:
            raise PdfError("Select some text first.")
        a.Subtype = Name(MARKUP[kind])
        quads, body = [], []
        if kind == "highlight":
            gs = content.opacity(op, "Multiply")
            body.append(rgb_op(color, "rg"))
        else:
            body.append(rgb_op(color, "rg"))
        for x0, y0, x1, y1 in rects:
            quads += [geom.pt(g.d2u, *p) for p in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
            h = y1 - y0
            if kind == "highlight":
                body.append(f"{x0:.2f} {y0:.2f} {x1 - x0:.2f} {h:.2f} re f")
            else:
                t = max(0.6, h * 0.06)
                y = y0 + h * (0.90 if kind == "underline" else 0.55)
                body.append(f"{x0:.2f} {y:.2f} {x1 - x0:.2f} {t:.2f} re f")
        a.QuadPoints = _flat(quads)
        rect = geom.union(rects)
        body = "\n".join(body)
    elif kind == "ink":
        strokes = [[tuple(p[:2]) for p in s] for s in spec["strokes"] if s]
        if not strokes:
            raise PdfError("Nothing was drawn.")
        a.Subtype = Name.Ink
        a.InkList = Array([_flat([geom.pt(g.d2u, *p) for p in s]) for s in strokes])
        a.BS = Dictionary(W=w)
        if spec.get("marker"):
            gs = content.opacity(op, "Multiply")
            a.WaraqMarker = True
        body = f"{rgb_op(color, 'RG')} {w:.2f} w 1 J 1 j " + " ".join(_smooth(s) + " S" for s in strokes)
        rect = _pad(geom.bbox([p for s in strokes for p in s]), w / 2 + 1)
    elif kind in ("rect", "ellipse"):
        r = geom.norm(spec["rect"])
        a.Subtype = Name.Square if kind == "rect" else Name.Circle
        a.BS = Dictionary(W=w)
        i = _pad(r, -w / 2)
        shape = f"{i[0]:.2f} {i[1]:.2f} {i[2] - i[0]:.2f} {i[3] - i[1]:.2f} re" if kind == "rect" else _ellipse(i)
        fill = spec.get("fill")
        body = f"{rgb_op(color, 'RG')} {w:.2f} w "
        if fill:
            a.IC = Array([round(v, 4) for v in rgb(fill)])
            body += rgb_op(fill, "rg") + " " + shape + " B"
        else:
            body += shape + " S"
        rect = r
    elif kind in ("line", "arrow"):
        p, q = [tuple(map(float, v[:2])) for v in spec["points"]]
        a.Subtype = Name.Line
        a.L = _flat([geom.pt(g.d2u, *p), geom.pt(g.d2u, *q)])
        a.BS = Dictionary(W=w)
        pts = [p, q]
        body = f"{rgb_op(color, 'RG')} {rgb_op(color, 'rg')} {w:.2f} w 1 J "
        end = q
        if kind == "arrow":
            a.LE = Array([Name("/None"), Name.ClosedArrow])
            head, extra = _arrow(q, p, w)
            pts += extra
            end = (sum(v[0] for v in extra) / 2, sum(v[1] for v in extra) / 2)
            body += head + " "
        body += "%.2f %.2f m %.2f %.2f l S" % (*p, *end)
        rect = _pad(geom.bbox(pts), w / 2 + 1)
    elif kind == "note":
        x, y = spec["rect"][:2]
        rect = (x, y, x + 20, y + 20)
        a.Subtype, a.Name = Name.Text, Name.Comment
        body = (f"{rgb_op(color, 'rg')} 0.25 0.25 0.25 RG 0.8 w {x + 1:.2f} {y + 1.5:.2f} m {x + 19:.2f} {y + 1.5:.2f} l "
                f"{x + 19:.2f} {y + 14:.2f} l {x + 10:.2f} {y + 14:.2f} l {x + 5.5:.2f} {y + 18.5:.2f} l "
                f"{x + 5.5:.2f} {y + 14:.2f} l {x + 1:.2f} {y + 14:.2f} l h B "
                f"{x + 4.5:.2f} {y + 5.5:.2f} m {x + 15.5:.2f} {y + 5.5:.2f} l S "
                f"{x + 4.5:.2f} {y + 9:.2f} m {x + 12:.2f} {y + 9:.2f} l S")
    elif kind == "text":
        r = geom.norm(spec["rect"])
        st = Style.of(spec.get("style"))
        pad = 4
        blk = typeset.TextBlock(spec.get("text") or "", st, max(10, r[2] - r[0] - 2 * pad))
        r = (r[0], r[1], r[2], max(r[3] if spec.get("keep_height") else 0, r[1] + blk.height + 2 * pad))
        a.Subtype = Name.FreeText
        a.Contents = String(spec.get("text") or "")
        a.DA = String("/Helv %.4g Tf %s" % (st.size, rgb_op(st.color, "rg")))
        a.WaraqStyle = String(pikepdf_json(st.__dict__))
        body = b""
        fill, border = spec.get("fill"), spec.get("border")
        a.C = Array([round(v, 4) for v in rgb(fill)]) if fill else Array([])
        tip = spec.get("callout")
        rect = r
        bw = w if border else 0
        a.BS = Dictionary(W=bw)
        if border:
            a.WaraqBorder = String(border)
        if tip:
            tip = tuple(map(float, tip[:2]))
            edge = _nearest_edge(r, tip)
            head, extra = _arrow(tip, edge, w)
            a.CL = _flat([geom.pt(g.d2u, *tip), geom.pt(g.d2u, *edge)])
            a.IT = Name.FreeTextCallout
            a.LE = Name.ClosedArrow
            c = border or st.color
            body += f"{rgb_op(c, 'RG')} {rgb_op(c, 'rg')} {w:.2f} w {head} {edge[0]:.2f} {edge[1]:.2f} m {tip[0]:.2f} {tip[1]:.2f} l S\n".encode()
            rect = _pad(geom.union([r, geom.bbox([tip, *extra])]), 1)
            a.WaraqBox = _flat([(r[0] - rect[0], r[1] - rect[1]), (r[2] - rect[0], r[3] - rect[1])])
        if fill or border:
            i = _pad(r, -bw / 2)
            body += (f"{rgb_op(border or '#000000', 'RG')} {rgb_op(fill or '#ffffff', 'rg')} {bw:.2f} w "
                     f"{i[0]:.2f} {i[1]:.2f} {i[2] - i[0]:.2f} {i[3] - i[1]:.2f} re "
                     f"{'B' if fill and border else 'f' if fill else 'S'}\n").encode()
        t, fonts = blk.draw(pdf, r[0] + pad, r[1] + pad)
        body += t
    elif kind == "stamp":
        r = rect = geom.norm(spec["rect"])
        a.Subtype = Name.Stamp
        a.Name = Name.Signature if spec.get("signature") else Name.Image
        xobjects = {"IM": content.image_stream(pdf, spec["image"])}
        body = "q %.3f 0 0 %.3f %.3f %.3f cm /IM Do Q" % (r[2] - r[0], r[1] - r[3], r[0], r[3])
    else:
        raise PdfError(f"Unknown annotation type: {kind}")

    a.Rect = Array([round(v, 3) for v in geom.rect(g.d2u, rect)])
    a.AP = Dictionary(N=_form(pdf, g, rect, body.encode() if isinstance(body, str) else body, fonts, gs, xobjects))
    return a


def pikepdf_json(d):
    import json
    return json.dumps(d)


def _nearest_edge(r, tip):
    cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
    opts = [(r[0], cy), (r[2], cy), (cx, r[1]), (cx, r[3])]
    return min(opts, key=lambda p: math.dist(p, tip))


def _list(page):
    a = page.obj.get("/Annots")
    if a is None:
        page.obj.Annots = a = Array([])
    return a


def add(pdf, page, spec):
    a = pdf.make_indirect(build(pdf, page, spec))
    a.P = page.obj
    _list(page).append(a)
    return str(a.NM)


def read(pdf, page):
    """Every markup annotation on the page, described in display space."""
    import json
    g = geom.PageGeom(page)
    out = []
    for i, a in enumerate(page.obj.get("/Annots") or []):
        try:
            kind = KINDS.get(str(a.get("/Subtype")))
            if not kind or int(a.get("/F", 0)) & 2:
                continue
            c = [float(v) for v in a.get("/C", [])]
            d = dict(index=i, nm=str(a.get("/NM", "")), kind=kind, contents=str(a.get("/Contents", "")),
                     author=str(a.get("/T", "")), modified=str(a.get("/M", "")),
                     rect=[round(v, 2) for v in geom.rect(g.u2d, geom.norm([float(v) for v in a.Rect]))],
                     color=_hex(c), opacity=float(a.get("/CA", 1)),
                     width=float(a.BS.get("/W", 1)) if "/BS" in a else 1,
                     fill=_hex([float(v) for v in a.IC]) if "/IC" in a and len(a.IC) == 3 else None)
            if kind == "ink":
                d["strokes"] = [[list(geom.pt(g.u2d, float(s[k]), float(s[k + 1]))) for k in range(0, len(s) - 1, 2)]
                                for s in a.InkList]
                d["marker"] = bool(a.get("/WaraqMarker", False))
            elif kind == "line":
                v = [float(x) for x in a.L]
                d["points"] = [list(geom.pt(g.u2d, v[0], v[1])), list(geom.pt(g.u2d, v[2], v[3]))]
                if "/LE" in a and any("Arrow" in str(x) for x in a.LE):
                    d["kind"] = "arrow"
            elif kind in MARKUP and "/QuadPoints" in a:
                q = [float(x) for x in a.QuadPoints]
                d["rects"] = [list(geom.bbox([geom.pt(g.u2d, q[k + j], q[k + j + 1]) for j in range(0, 8, 2)]))
                              for k in range(0, len(q) - 7, 8)]
            elif kind == "text":
                d["text"] = d["contents"]
                d["style"] = json.loads(str(a.WaraqStyle)) if "/WaraqStyle" in a else None
                d["fill"] = _hex(c) if len(c) == 3 else None
                d["border"] = str(a.WaraqBorder) if "/WaraqBorder" in a else None
                if "/CL" in a and "/WaraqBox" in a:
                    v = [float(x) for x in a.CL]
                    d["callout"] = list(geom.pt(g.u2d, v[0], v[1]))
                    b = [float(x) for x in a.WaraqBox]
                    d["rect_outer"] = d["rect"]
                    d["rect"] = [d["rect"][0] + b[0], d["rect"][1] + b[1], d["rect"][0] + b[2], d["rect"][1] + b[3]]
            out.append(d)
        except Exception:
            continue                    # a malformed annotation must not hide the others
    return out


def _hex(c):
    if len(c) == 1:
        c = c * 3
    if len(c) == 4:
        c = [(1 - v) * (1 - c[3]) for v in c[:3]]
    if len(c) != 3:
        return None
    return "#%02x%02x%02x" % tuple(round(max(0, min(1, v)) * 255) for v in c)


def _find(pdf, page, index, nm=None):
    arr = _list(page)
    if nm:
        for i, a in enumerate(arr):
            if str(a.get("/NM", "")) == nm:
                return arr, i, a
    if not 0 <= index < len(arr):
        raise PdfError("That annotation no longer exists.")
    return arr, index, arr[index]


def update(pdf, page, index, changes, nm=None):
    """Move, resize or restyle. Annotations we understand fully are rebuilt; others are mapped."""
    arr, i, a = _find(pdf, page, index, nm)
    cur = next((d for d in read(pdf, page) if d["index"] == i), None)
    if cur is None:
        raise PdfError("That annotation cannot be edited.")
    new_rect = changes.pop("rect", None)
    kind = cur["kind"]
    if set(changes) <= {"contents"} and new_rect is None:
        a.Contents, a.M = String(changes.get("contents", "")), String(_now())
        return
    can_build = kind in ("highlight", "underline", "strikeout", "ink", "rect", "ellipse", "line", "arrow", "note") \
        or (kind == "text" and cur["style"])
    if can_build:
        spec = {**cur, **changes}
        spec["nm"] = cur["nm"] or None
        if new_rect:
            old, new = cur["rect"], geom.norm(new_rect)
            sx = (new[2] - new[0]) / max(old[2] - old[0], 0.01)
            sy = (new[3] - new[1]) / max(old[3] - old[1], 0.01)

            def mp(p):
                return [new[0] + (p[0] - old[0]) * sx, new[1] + (p[1] - old[1]) * sy]
            spec["rect"] = new
            spec["keep_height"] = True
            for k in ("strokes",):
                if k in spec:
                    spec[k] = [[mp(p) for p in s] for s in spec[k]]
            if "points" in spec and "points" not in changes:
                spec["points"] = [mp(p) for p in spec["points"]]
            if "rects" in spec:
                spec["rects"] = [[*mp(r[:2]), *mp(r[2:])] for r in spec["rects"]]
        b = pdf.make_indirect(build(pdf, page, spec))
        if "/CreationDate" in a:
            b.CreationDate = a.CreationDate
        b.P = page.obj
        arr[i] = b
        return
    g = geom.PageGeom(page)
    if new_rect:
        a.Rect = Array([round(v, 3) for v in geom.rect(g.d2u, geom.norm(new_rect))])
    if "contents" in changes:
        a.Contents = String(changes["contents"])
    a.M = String(_now())


def delete(pdf, page, index, nm=None):
    arr, i, a = _find(pdf, page, index, nm)
    pop = a.get("/Popup")
    del arr[i]
    if pop is not None:
        for k in range(len(arr) - 1, -1, -1):
            if arr[k].is_indirect and arr[k].objgen == pop.objgen:
                del arr[k]


def erase(pdf, page, trail, radius):
    """Eraser: cuts ink strokes where the trail passes and removes other annotations it touches."""
    dense = _dense([tuple(p) for p in trail], max(radius / 2, 1))
    hit = 0
    for d in reversed(read(pdf, page)):
        r = _pad(d["rect"], radius)
        near = [p for p in dense if r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]]
        if not near:
            continue
        reach = radius + d["width"] / 2
        if d["kind"] == "ink":
            keep, cut = [], False
            for s in d["strokes"]:
                part = []
                for p in _dense([tuple(q) for q in s], 2):
                    if any(math.dist(p, q) <= reach for q in near):
                        cut = True
                        if len(part) > 1:
                            keep.append(part)
                        part = []
                    else:
                        part.append(p)
                if len(part) > 1:
                    keep.append(part)
            if not cut:
                continue
            hit += 1
            if keep:
                update(pdf, page, d["index"], dict(strokes=keep), d["nm"])
            else:
                delete(pdf, page, d["index"], d["nm"])
        elif d["kind"] in ("line", "arrow"):
            if any(math.dist(p, q) <= reach for p in _dense([tuple(v) for v in d["points"]], 2) for q in near):
                delete(pdf, page, d["index"], d["nm"])
                hit += 1
        else:
            if any(d["rect"][0] <= p[0] <= d["rect"][2] and d["rect"][1] <= p[1] <= d["rect"][3] for p in near):
                delete(pdf, page, d["index"], d["nm"])
                hit += 1
    return hit


def _dense(pts, step):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def flatten(pdf, page, forms=True):
    """Merge annotation appearances into the page content."""
    arr = page.obj.get("/Annots")
    if not arr:
        return 0
    keep, n = Array([]), 0
    for a in arr:
        sub, f = str(a.get("/Subtype")), int(a.get("/F", 0))
        if sub == "/Link" or (sub == "/Widget" and not forms):
            keep.append(a)
            continue
        if sub == "/Popup" or f & 2 or "/AP" not in a or "/N" not in a.AP:
            continue
        ap = a.AP.N
        if not isinstance(ap, pikepdf.Stream):
            st = a.get("/AS")
            ap = ap.get(str(st)) if st is not None else None
            if not isinstance(ap, pikepdf.Stream):
                continue
        m = [float(v) for v in ap.get("/Matrix", geom.IDENT)]
        bb = geom.rect(m, geom.norm([float(v) for v in ap.get("/BBox", [0, 0, 1, 1])]))
        r = geom.norm([float(v) for v in a.Rect])
        if bb[2] - bb[0] < 1e-6 or bb[3] - bb[1] < 1e-6:
            continue
        sx, sy = (r[2] - r[0]) / (bb[2] - bb[0]), (r[3] - r[1]) / (bb[3] - bb[1])
        ap.Type, ap.Subtype = Name.XObject, Name.Form
        content.draw_on_page(pdf, page, b"/AP Do", matrix=(sx, 0, 0, sy, r[0] - bb[0] * sx, r[1] - bb[1] * sy),
                             xobjects={"AP": ap})
        n += 1
    page.obj.Annots = keep
    return n
