"""Line breaking, alignment and drawing of text in display space (y down)."""
import unicodedata as ud
from dataclasses import dataclass, field

from . import fonts, shaping


@dataclass
class Style:
    font: str = ""
    size: float = 12
    color: str = "#000000"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    align: str = "auto"        # auto | left | center | right | justify
    leading: float = 1.25

    @classmethod
    def of(cls, d):
        d = d or {}
        s = cls(**{k: d[k] for k in cls.__dataclass_fields__ if d.get(k) is not None})
        s.size = max(1.0, min(1000.0, float(s.size)))
        return s


def rgb(color):
    c = (color or "#000000").lstrip("#")
    if len(c) == 3:
        c = "".join(x * 2 for x in c)
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_op(color, op):
    return "%.4g %.4g %.4g %s" % (*rgb(color), op)


@dataclass
class Line:
    glyphs: list = field(default_factory=list)   # visual order: (char, source, face_tuple, width)
    width: float = 0
    rtl: bool = False
    last: bool = True                            # last line of its paragraph


class TextBlock:
    """Text laid out in a given width. width=None means no wrapping."""

    def __init__(self, text, style, width=None):
        self.style = style
        self.primary = fonts.get_face(style.font or fonts.default_family(), style.bold, style.italic)
        self.lines = []
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        for para in text.split("\n"):
            self._paragraph(para, width)
        self.box_w = width if width else max((l.width for l in self.lines), default=0)
        f = self.primary[0]
        self.asc = f.ascent * style.size / 1000
        self.desc = -f.descent * style.size / 1000
        self.step = style.size * style.leading
        self.height = self.asc + self.desc + self.step * (len(self.lines) - 1)

    def _paragraph(self, para, width):
        size = self.style.size
        rtl = shaping.base_is_rtl(para)
        items = []
        for disp, src in shaping.shape(para):
            face = fonts.face_for_char(disp, self.primary, self.style.bold, self.style.italic)
            if not face[0].has(disp) and disp != src:       # font without joined forms
                disp = src[0]
                face = fonts.face_for_char(disp, self.primary, self.style.bold, self.style.italic)
            w = 0 if ud.category(src[0]) in ("Mn", "Cf") else face[0].width(disp) * size / 1000
            items.append((disp, src, face, w))
        start = 0
        n = len(items)
        while True:
            end, w, brk = start, 0.0, None
            while end < n:
                w2 = w + items[end][3]
                if width and w2 > width + 0.01 and end > start and not items[end][1].isspace():
                    break
                w = w2
                if items[end][1].isspace() or items[end][1] == "-":
                    brk = end + 1
                end += 1
            if end < n and brk and brk > start:
                end = brk
            self._line(items[start:end], rtl, last=end >= n)
            start = end
            if start >= n:
                break

    def _line(self, items, rtl, last):
        while items and items[-1][1].isspace():
            items = items[:-1]
        out = []
        for i, mirror in shaping.visual_order([it[1][0] for it in items], rtl):
            d, s, f, w = items[i]
            out.append((mirror if mirror and f[0].has(mirror) else d, s, f, w))
        self.lines.append(Line(out, sum(i[3] for i in items), rtl, last))

    def draw(self, pdf, x, y, opacity_gs=None, invisible=False):
        """Draw with the top-left corner at (x, y). Returns (content bytes, {name: font})."""
        st = self.style
        used, names, ops, bars = {}, {}, [], []
        ops.append(rgb_op(st.color, "rg"))
        base = y + self.asc
        for ln in self.lines:
            al = st.align
            if al == "auto" or (al == "justify" and ln.last):
                al = "right" if ln.rtl else "left"
            lx = x
            extra = 0
            if al == "right":
                lx = x + self.box_w - ln.width
            elif al == "center":
                lx = x + (self.box_w - ln.width) / 2
            elif al == "justify":
                sp = sum(1 for g in ln.glyphs if g[1] == " ")
                extra = (self.box_w - ln.width) / sp if sp else 0
            cx, i = lx, 0
            while i < len(ln.glyphs):
                face = ln.glyphs[i][2]
                j, codes, adv = i, [], 0
                while j < len(ln.glyphs) and ln.glyphs[j][2] == face:
                    ch, src, _, w = ln.glyphs[j]
                    g = face[0].gid(ch)
                    used.setdefault(face[0], {}).setdefault(g, src)
                    codes.append(f"<{g:04X}>")
                    adv += w
                    if w == 0:           # combining marks must not advance
                        codes.append("%.4g" % face[0].width(ch))
                    if extra and src == " ":
                        codes.append("%.5g" % (-extra * 1000 / st.size))
                        adv += extra
                    j += 1
                fname = names.setdefault(face[0], f"WF{len(names)}")
                skew = -0.21 if face[2] else 0
                mode = 3 if invisible else 2 if face[1] else 0
                pre = ""
                if mode == 2:
                    pre = "%s %.4g w " % (rgb_op(st.color, "RG"), st.size * 0.03)
                body = "".join(codes).replace("><", "")
                ops.append(f"{pre}BT /{fname} {st.size:.5g} Tf {mode} Tr "
                           f"1 0 {-skew:.4g} -1 {cx:.3f} {base:.3f} Tm [{body}] TJ ET")
                cx += adv
                i = j
            right = cx
            th = max(0.4, st.size * 0.06)
            if st.underline and ln.glyphs:
                bars.append(f"{lx:.3f} {base + st.size * 0.11:.3f} {right - lx:.3f} {th:.3f} re f")
            if st.strike and ln.glyphs:
                bars.append(f"{lx:.3f} {base - st.size * 0.28:.3f} {right - lx:.3f} {th:.3f} re f")
            base += self.step
        res = {names[f]: fonts.embed(pdf, f, u) for f, u in used.items()}
        return "\n".join(ops + bars).encode("ascii"), res
