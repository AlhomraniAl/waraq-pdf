"""Comparing two documents: which pages match, which words changed, what looks different."""
import difflib

import cv2
import numpy as np

from . import geom
from .render import fold, merge_rects


def words(r, i):
    out, rows = [], []
    for run in sorted(r.lines(i), key=lambda x: x["rect"][1] + x["rect"][3]):   # by position, not paint order
        y0, y1 = run["rect"][1], run["rect"][3]
        if rows and min(y1, rows[-1][1]) - max(y0, rows[-1][0]) > 0.5 * (y1 - y0):
            rows[-1][2].append(run)
        else:
            rows.append((y0, y1, [run]))
    for run in [x for row in rows for x in sorted(row[2], key=lambda x: x["rect"][0])]:
        cur = []
        for c in [*run["chars"], (" ", 0, 0, 0, 0)]:
            if c[0].isspace():
                if cur:
                    out.append(("".join(x[0] for x in cur), geom.union(x[1:] for x in cur)))
                cur = []
            else:
                cur.append(c)
    return out


def align(a, b):
    """Pair pages by similarity so an inserted page does not shift everything after it."""
    n, m = len(a), len(b)
    if n * m > 250_000:                              # very large pair: same page numbers
        return [(i if i < n else None, i if i < m else None) for i in range(max(n, m))]
    sa, sb = [set(x) for x in a], [set(x) for x in b]

    def sim(i, j):
        if not sa[i] and not sb[j]:
            return 0.5
        return len(sa[i] & sb[j]) / max(1, len(sa[i] | sb[j]))
    S = np.zeros((n + 1, m + 1))
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            S[i, j] = max(S[i - 1, j], S[i, j - 1], S[i - 1, j - 1] + sim(i - 1, j - 1) + 0.05)
    out, i, j = [], n, m
    while i or j:
        if i and j and S[i, j] == S[i - 1, j - 1] + sim(i - 1, j - 1) + 0.05 and \
                (sim(i - 1, j - 1) > 0.15 or n == m):
            i, j = i - 1, j - 1
            out.append((i, j))
        elif i and (not j or S[i - 1, j] >= S[i, j - 1]):
            i -= 1
            out.append((i, None))
        else:
            j -= 1
            out.append((None, j))
    return out[::-1]


def visual(ra, i, rb, j, scale=1.0):
    """Changed regions, in display points of each page."""
    A = np.array(ra.image(i, scale).convert("L"))
    B = np.array(rb.image(j, scale).convert("L"))
    if A.shape != B.shape:
        B2 = cv2.resize(B, (A.shape[1], A.shape[0]), interpolation=cv2.INTER_AREA)
    else:
        B2 = B
    d = cv2.absdiff(cv2.GaussianBlur(A, (3, 3), 0), cv2.GaussianBlur(B2, (3, 3), 0))
    mask = cv2.dilate((d > 40).astype(np.uint8), np.ones((9, 13), np.uint8))
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        out.append([round(v / scale, 1) for v in (x, y, x + w, y + h)])
    out.sort(key=lambda r: (r[1], r[0]))
    kx, ky = B.shape[1] / A.shape[1], B.shape[0] / A.shape[0]
    return out[:200], [[r[0] * kx, r[1] * ky, r[2] * kx, r[3] * ky] for r in out[:200]]


def compare(ra, rb, job):
    wa, wb = [], []
    total = ra.count + rb.count
    for i in range(ra.count):
        job.step(i, total * 2, "Reading the first document")
        wa.append(words(ra, i))
    for i in range(rb.count):
        job.step(ra.count + i, total * 2, "Reading the second document")
        wb.append(words(rb, i))
    ka = [[fold(w[0], True) for w in p] for p in wa]
    kb = [[fold(w[0], True) for w in p] for p in wb]
    pairs = align(ka, kb)
    out = []
    for n, (i, j) in enumerate(pairs):
        job.step(total + int(n * total / max(1, len(pairs))), total * 2, "Comparing pages")
        if i is None or j is None:
            out.append(dict(a=i, b=j, status="added" if i is None else "removed", changes=[], ra=[], rb=[], va=[], vb=[]))
            continue
        ch, r1, r2 = [], [], []
        for tag, a0, a1, b0, b1 in difflib.SequenceMatcher(None, ka[i], kb[j], autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            old, new = wa[i][a0:a1], wb[j][b0:b1]
            ch.append(dict(old=" ".join(w[0] for w in old)[:300], new=" ".join(w[0] for w in new)[:300]))
            r1 += merge_rects([w[1] for w in old])
            r2 += merge_rects([w[1] for w in new])
        va, vb = visual(ra, i, rb, j)
        status = "text" if ch else "visual" if va else "same"
        out.append(dict(a=i, b=j, status=status, changes=ch, ra=r1, rb=r2, va=va, vb=vb))
    return out
