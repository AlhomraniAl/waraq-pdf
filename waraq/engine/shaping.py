"""Arabic letter joining and right-to-left ordering, with no external libraries.

shape() replaces letters with their joined presentation forms (every common Windows
font has them). visual_order() implements the implicit part of the Unicode
Bidirectional Algorithm (UAX #9), which is what plain text without embedding
controls needs.
"""
import unicodedata as ud


def _tables():
    forms, liga = {}, {}
    for cp in list(range(0xFB50, 0xFDFD)) + list(range(0xFE70, 0xFEFD)):
        dec = ud.decomposition(chr(cp))
        if not dec.startswith("<"):
            continue
        kind, *cps = dec.split()
        kind = kind.strip("<>")
        if kind not in ("isolated", "final", "initial", "medial"):
            continue
        src = "".join(chr(int(c, 16)) for c in cps)
        if len(src) == 1:
            forms.setdefault(src, {}).setdefault(kind, chr(cp))
        elif len(src) == 2 and src[0] == "\u0644" and src[1] in "\u0622\u0623\u0625\u0627":
            liga.setdefault(src, {})[kind] = chr(cp)
    return forms, liga


FORMS, LIGA = _tables()
TATWEEL = "\u0640"


def _transparent(ch):
    return ud.category(ch) in ("Mn", "Me", "Cf") and ch != "\u200c"


def _joins_next(ch):
    return ch == TATWEEL or "initial" in FORMS.get(ch, ())


def _joins_prev(ch):
    return ch == TATWEEL or "final" in FORMS.get(ch, ())


def shape(text):
    """Return [(display_char, source_text)] in logical order."""
    n = len(text)
    out = []
    i = 0
    while i < n:
        ch = text[i]
        if ch not in FORMS:
            out.append((ch, ch))
            i += 1
            continue
        p = i - 1
        while p >= 0 and _transparent(text[p]):
            p -= 1
        prev = p >= 0 and _joins_next(text[p]) and _joins_prev(ch)
        pair = text[i:i + 2]
        if pair in LIGA:
            out.append((LIGA[pair]["final" if prev else "isolated"], pair))
            i += 2
            continue
        q = i + 1
        while q < n and _transparent(text[q]):
            q += 1
        nxt = q < n and _joins_next(ch) and _joins_prev(text[q])
        kind = ("medial" if prev and nxt else "final" if prev else "initial" if nxt else "isolated")
        f = FORMS[ch]
        out.append((f.get(kind) or f.get("isolated") or ch, ch))
        i += 1
    return out


def base_is_rtl(text):
    for ch in text:
        b = ud.bidirectional(ch)
        if b == "L":
            return False
        if b in ("R", "AL"):
            return True
    return False


_MIRROR = {a: b for a, b in ["()", ")(", "[]", "][", "{}", "}{", "<>", "><", "«»", "»«"]}


def visual_order(chars, rtl):
    """chars: list of single characters (logical). Returns [(index, mirrored_char_or_None)]."""
    n = len(chars)
    base = 1 if rtl else 0
    t = [ud.bidirectional(c) or "L" for c in chars]
    e = "R" if rtl else "L"
    prev = e
    for i in range(n):                                   # W1
        if t[i] == "NSM":
            t[i] = prev
        prev = t[i]
    strong = e
    for i in range(n):                                   # W2, W3
        if t[i] in ("L", "R", "AL"):
            strong = t[i]
        elif t[i] == "EN" and strong == "AL":
            t[i] = "AN"
    t = ["R" if x == "AL" else x for x in t]
    for i in range(1, n - 1):                            # W4
        if t[i] in ("ES", "CS") and t[i - 1] == t[i + 1] == "EN":
            t[i] = "EN"
        elif t[i] == "CS" and t[i - 1] == t[i + 1] == "AN":
            t[i] = "AN"
    i = 0
    while i < n:                                         # W5, W6
        if t[i] == "ET":
            j = i
            while j < n and t[j] == "ET":
                j += 1
            near = (i > 0 and t[i - 1] == "EN") or (j < n and t[j] == "EN")
            t[i:j] = ["EN" if near else "ON"] * (j - i)
            i = j
        else:
            if t[i] in ("ES", "CS"):
                t[i] = "ON"
            i += 1
    strong = e
    for i in range(n):                                   # W7
        if t[i] in ("L", "R"):
            strong = t[i]
        elif t[i] == "EN" and strong == "L":
            t[i] = "L"
    i = 0
    while i < n:                                         # N1, N2
        if t[i] in ("L", "R", "EN", "AN"):
            i += 1
            continue
        j = i
        while j < n and t[j] not in ("L", "R", "EN", "AN"):
            j += 1
        a = e if i == 0 else ("L" if t[i - 1] == "L" else "R")
        b = e if j == n else ("L" if t[j] == "L" else "R")
        t[i:j] = [a if a == b else e] * (j - i)
        i = j
    lv = []
    for x in t:
        if base == 0:
            lv.append(0 if x == "L" else 1 if x == "R" else 2)
        else:
            lv.append(1 if x == "R" else 2)
    k = n                                                # L1: trailing spaces
    while k > 0 and chars[k - 1].isspace():
        k -= 1
        lv[k] = base
    order = list(range(n))
    if lv:                                               # L2
        for level in range(max(lv), 0, -1):
            i = 0
            while i < n:
                if lv[order[i]] >= level:
                    j = i
                    while j < n and lv[order[j]] >= level:
                        j += 1
                    order[i:j] = order[i:j][::-1]
                    i = j
                else:
                    i += 1
    return [(i, _MIRROR.get(chars[i]) if lv[i] % 2 else None) for i in order]
