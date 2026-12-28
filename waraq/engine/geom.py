"""Coordinate systems.

Display space: what the reader sees. Origin top-left, y down, unit = 1 pt, page
rotation and crop box already applied. The UI only ever speaks display space.
User space: raw PDF coordinates.
Matrices are PDF style 6-tuples acting on row vectors.
"""

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """Apply m first, then n."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D,
            e * A + f * C + E, e * B + f * D + F)


def inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ZeroDivisionError("singular matrix")
    return (d / det, -b / det, -c / det, a / det,
            (c * f - d * e) / det, (b * e - a * f) / det)


def pt(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def corners(m, r):
    x0, y0, x1, y1 = r
    return [pt(m, x0, y0), pt(m, x1, y0), pt(m, x1, y1), pt(m, x0, y1)]


def bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def rect(m, r):
    """Bounding rectangle of r after transformation by m."""
    return bbox(corners(m, r))


def norm(r):
    return (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))


def intersect(a, b):
    r = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return r if r[2] > r[0] and r[3] > r[1] else None


def union(rects):
    rects = list(rects)
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


class PageGeom:
    """Size and coordinate mapping of one pikepdf page."""

    def __init__(self, page):
        obj = page.obj
        media = norm([float(v) for v in (inherited(obj, "/MediaBox") or [0, 0, 612, 792])])
        crop = inherited(obj, "/CropBox")
        box = media
        if crop is not None:
            box = intersect(norm([float(v) for v in crop]), media) or media
        self.box = x0, y0, x1, y1 = box
        self.rotate = int(inherited(obj, "/Rotate") or 0) % 360
        w, h = x1 - x0, y1 - y0
        self.w, self.h = (h, w) if self.rotate in (90, 270) else (w, h)
        self.d2u = {0: (1, 0, 0, -1, x0, y1), 90: (0, 1, 1, 0, x0, y0),
                    180: (-1, 0, 0, 1, x1, y0), 270: (0, -1, -1, 0, x1, y1)}[self.rotate]
        self.u2d = inv(self.d2u)


def inherited(obj, key):
    seen = 0
    while obj is not None and seen < 64:
        if key in obj:
            return obj[key]
        obj = obj.get("/Parent")
        seen += 1
    return None
