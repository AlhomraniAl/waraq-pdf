import io
import os
import time
from pathlib import Path

import numpy as np
import pikepdf
import pytest
from conftest import ARABIC, scan_image
from PIL import Image, features

from waraq.engine import (Cancelled, NeedPassword, PdfError, annots, compare, content, convert, document, geom, jobs,
                          ocr, pages, shaping, tools, typeset)
from waraq.engine.document import Document
from waraq.engine.render import Renderer, clean


def text(d, i=0):
    return clean(" ".join(r["text"] for r in d.renderer.lines(i)))


def line(d, part, i=0):
    return next(r for r in d.renderer.lines(i) if part in clean(r["text"]))


# ------------------------------------------------------------------ text direction

def test_shaping_and_bidi():
    s = shaping.shape("سلام")
    assert [x[1] for x in s] == ["س", "لا", "م"]
    assert s[0][0] == "\uFEB3" and s[1][0] == "\uFEFC" and s[2][0] == "\uFEE1"
    order = [i for i, _ in shaping.visual_order(list("אב 12 ab"), True)]
    assert "".join("אב 12 ab"[i] for i in order) == "ab 12 בא"
    m = shaping.visual_order(list("(א)"), True)
    assert m[0][1] == "(" and m[2][1] == ")"


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_arabic_text_round_trip_on_rotated_pages(doc, rotate):
    doc.edit("r", lambda p: pages.rotate(p, [0], rotate), [0])
    doc.edit("t", lambda p: content.write_text(p, p.pages[0], ARABIC, dict(size=16), 60, 300, 480), [0])
    r = line(doc, "مرحبا")
    assert clean(r["text"]) == ARABIC
    assert abs(r["rect"][0] - 60) < 480 and 295 < r["rect"][1] < 310
    assert doc.renderer.search(0, "عربي")[0]["rects"]


# --------------------------------------------------------------------- text editing

def test_edit_existing_line_really_replaces_it(doc):
    r = line(doc, "Secret")
    st = doc.renderer.style_at(0, r["rect"])
    assert st["size"] == 14 and st["upright"]
    before = text(doc)
    doc.edit("e", lambda p: tools.replace_text(p, 0, [r["rect"]], "Public note", dict(size=14),
                                               (r["rect"][0], st["baseline"], None)), [0])
    t = text(doc)
    assert "Secret" not in t and "12345" not in t and "Public note" in t and "first line" in t
    n = line(doc, "Public")
    assert abs(n["rect"][1] - r["rect"][1]) < 3 and abs(n["rect"][0] - r["rect"][0]) < 1
    doc.go(0)
    assert text(doc) == before


def test_edit_paragraph_reflows(doc):
    b = next(b for b in convert.paragraphs(doc.renderer.lines(0)) if "first line" in b["text"])
    assert len(b["lines"]) == 3 and b["text"].endswith("then ends here.")
    st = doc.renderer.style_at(0, b["lines"][0]["rect"])
    new = "Completely rewritten paragraph with enough words that it needs to wrap across several lines of the page."
    doc.edit("e", lambda p: tools.replace_text(p, 0, [x["rect"] for x in b["lines"]], new, dict(size=11),
                                               (b["rect"][0], st["baseline"], b["rect"][2] - b["rect"][0])), [0])
    assert new in text(doc) and "second line" not in text(doc)


def test_typeset_alignment():
    st = typeset.Style(size=12, align="justify")
    b = typeset.TextBlock("word " * 60, st, 200)
    assert len(b.lines) > 3 and all(l.width <= 200.1 for l in b.lines)


# --------------------------------------------------------------------- annotations

SPECS = [
    dict(kind="highlight", rects=[[72, 60, 200, 76]], color="#ffee00"),
    dict(kind="underline", rects=[[72, 60, 200, 76]], color="#ff0000"),
    dict(kind="strikeout", rects=[[72, 60, 200, 76]], color="#ff0000"),
    dict(kind="ink", strokes=[[[100, 500], [130, 480], [200, 520]]], width=3, color="#0000ff"),
    dict(kind="rect", rect=[100, 400, 200, 460], color="#00aa00", fill="#ddffdd"),
    dict(kind="ellipse", rect=[100, 400, 200, 460], color="#00aa00"),
    dict(kind="line", points=[[100, 400], [200, 460]], color="#00aa00"),
    dict(kind="arrow", points=[[100, 400], [200, 460]], color="#00aa00"),
    dict(kind="note", rect=[400, 100], contents="تعليق note"),
    dict(kind="text", rect=[300, 400, 500, 440], text="نص box", style=dict(size=14), fill="#ffffcc"),
    dict(kind="text", rect=[300, 400, 500, 440], text="callout", style=dict(size=14), border="#333333", callout=[250, 480]),
    dict(kind="stamp", rect=[300, 300, 400, 350], image=Image.new("RGBA", (50, 25), (200, 0, 0, 255))),
]


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s["kind"])
@pytest.mark.parametrize("rotate", [0, 90])
def test_annotation_visible_movable_deletable(doc, spec, rotate):
    doc.edit("r", lambda p: pages.rotate(p, [1], rotate), [1])
    base = np.array(doc.renderer.image(1, 1).convert("RGB")).astype(int)

    def changed():
        d = np.abs(np.array(doc.renderer.image(1, 1).convert("RGB")).astype(int) - base).sum(2) > 30
        ys, xs = np.where(d)
        return (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None
    nm = doc.edit("a", lambda p: annots.add(p, p.pages[1], dict(spec)), [1])
    a = annots.read(doc.pdf(), doc.pdf().pages[1])[0]
    outer = a.get("rect_outer") or a["rect"]
    c = changed()
    assert c and outer[0] - 3 <= c[0] and c[2] <= outer[2] + 3 and outer[1] - 3 <= c[1] and c[3] <= outer[3] + 3
    r = a["rect"]
    doc.edit("m", lambda p: annots.update(p, p.pages[1], a["index"], dict(rect=[r[0] + 50, r[1] - 40, r[2] + 50, r[3] - 40]), nm), [1])
    c2 = changed()
    if not spec.get("callout"):
        assert abs(c2[0] - c[0] - 50) <= 3 and abs(c2[1] - c[1] + 40) <= 3
    doc.edit("d", lambda p: annots.delete(p, p.pages[1], a["index"], nm), [1])
    assert changed() is None


def test_eraser_splits_ink(doc):
    doc.edit("a", lambda p: annots.add(p, p.pages[1], dict(kind="ink", strokes=[[[100, 500], [300, 500]]], width=2)), [1])
    assert doc.edit("e", lambda p: annots.erase(p, p.pages[1], [[200, 480], [200, 520]], 8), [1]) == 1
    s = annots.read(doc.pdf(), doc.pdf().pages[1])[0]["strokes"]
    assert len(s) == 2 and s[0][-1][0] < 195 and s[1][0][0] > 205


def test_flatten_keeps_appearance(doc):
    for s in SPECS:
        doc.edit("a", lambda p, s=s: annots.add(p, p.pages[0], dict(s)), [0])
    a = np.array(doc.renderer.image(0, 1)).astype(int)
    doc.edit("f", lambda p: annots.flatten(p, p.pages[0]), [0])
    b = np.array(doc.renderer.image(0, 1)).astype(int)
    assert not annots.read(doc.pdf(), doc.pdf().pages[0])
    assert (np.abs(a - b).sum(2) > 60).mean() < 0.002


# --------------------------------------------------------------------------- images

def test_image_edits(doc, photo):
    p = lambda: doc.pdf().pages[0]
    im = content.list_images(doc.pdf(), p())[0]
    assert im["rect"] == pytest.approx([72, 242, 372, 442], abs=1)
    doc.edit("m", lambda f: content.edit_image(f, f.pages[0], 0, "transform", matrix=(0.5, 0, 0, 0.5, 100, 0)), [0])
    assert content.list_images(doc.pdf(), p())[0]["rect"] == pytest.approx([136, 121, 286, 221], abs=1)
    doc.edit("c", lambda f: content.edit_image(f, f.pages[0], 0, "crop", rect=(136, 121, 211, 221)), [0])
    c = content.list_images(doc.pdf(), p())[0]
    assert c["rect"] == pytest.approx([136, 121, 211, 221], abs=1) and c["width"] == 300
    doc.edit("r", lambda f: content.edit_image(f, f.pages[0], 0, "replace", image=Image.new("RGB", (10, 10), "red")), [0])
    assert doc.renderer.image(0, 1).getpixel((170, 170))[:3] == (255, 0, 0)
    doc.edit("d", lambda f: content.edit_image(f, f.pages[0], 0, "delete"), [0])
    assert not content.list_images(doc.pdf(), p())
    doc.edit("i", lambda f: content.insert_image(f, f.pages[0], photo, (50, 50, 150, 120)), [0])
    assert content.list_images(doc.pdf(), p())[0]["rect"] == pytest.approx([50, 50, 150, 120], abs=1)
    assert "Secret" in text(doc)


# ---------------------------------------------------------------------------- pages

def test_page_operations(doc, tmp_path):
    first = text(doc, 0)
    doc.edit("o", lambda p: pages.reorder(p, [2, 0, 1]))
    assert "three" in text(doc, 0) and text(doc, 1) == first
    assert [(b["title"], b["page"]) for b in pages.outline(doc.pdf())] == [("First", 1), ("Second", 2), ("Third", 0)]
    doc.edit("d", lambda p: pages.duplicate(p, [1]))
    assert doc.renderer.count == 4 and text(doc, 1) == text(doc, 2)
    doc.edit("b", lambda p: pages.blank(p, 0, 2))
    assert doc.renderer.count == 6 and text(doc, 0) == ""
    doc.edit("r", lambda p: pages.rotate(p, [1, 2], 90), [1, 2])
    assert doc.renderer.sizes[1] == (842, 595)
    doc.edit("x", lambda p: pages.delete(p, [0, 1, 2]))
    assert doc.renderer.count == 3
    with pytest.raises(PdfError):
        doc.edit("all", lambda p: pages.delete(p, [0, 1, 2]))
    assert doc.renderer.count == 3


def test_deleted_page_content_is_gone(doc):
    doc.edit("d", lambda p: pages.delete(p, [2]))             # page 1 links to page 3
    raw = doc.rev.file.read_bytes()
    with pikepdf.open(doc.rev.file) as p:
        for o in p.objects:
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") != "/Image":
                raw += o.read_bytes()
    assert b"CONFIDENTIAL" not in raw and b"three last" not in raw


def test_extract_merge_split(doc, tmp_path, job):
    new = pages.extract(doc.pdf(), [2, 0])
    new.save(tmp_path / "x.pdf")
    e = Document(tmp_path / "x.pdf")
    assert e.renderer.count == 2 and "three" in text(e, 0)
    m = pages.merge([("A", doc.pdf()), ("ب", e.pdf())], job)
    m.save(tmp_path / "m.pdf")
    with pikepdf.open(tmp_path / "m.pdf") as q:
        o = pages.outline(q)
        assert len(q.pages) == 5 and [(b["title"], b["page"], len(b["kids"])) for b in o] == [("A", 0, 3), ("ب", 3, 2)]
    assert [len(x[1]) for x in pages.split_plan(doc.pdf(), "every", 2)] == [2, 1]
    assert [x[1] for x in pages.split_plan(doc.pdf(), "ranges", "1-2; 3")] == [[0, 1], [2]]
    assert len(pages.split_plan(doc.pdf(), "bookmarks", None)) == 3
    e.close()


def test_ranges():
    assert pages.parse_ranges("1-3, 7,9-", 10) == [0, 1, 2, 6, 8, 9]
    for bad in ("0", "3-1", "x", "11"):
        with pytest.raises(PdfError):
            pages.parse_ranges(bad, 10)


def test_furniture_and_watermark(doc, photo):
    doc.edit("n", lambda p: pages.furniture(p, [0, 1, 2], dict(slots={"bottom-center": "Page {page} of {pages}",
             "top-right": "تقرير"}, style=dict(size=10))))
    assert "Page 2 of 3" in text(doc, 1) and "تقرير" in text(doc, 1)
    r = line(doc, "Page 2 of 3", 1)["rect"]
    assert abs((r[0] + r[2]) / 2 - 297.5) < 2 and r[1] > 790
    doc.edit("w", lambda p: pages.watermark(p, [0, 1], dict(text="سري DRAFT", angle=45, opacity=.3)))
    assert "DRAFT" in "".join(doc.renderer.text(1).split())
    doc.edit("w", lambda p: pages.watermark(p, [2], dict(opacity=.3), image=photo))


def test_bookmark_editing(doc):
    tree = [dict(title="فصل", page=1, top=100, open=True, kids=[dict(title="Sub", page=2, top=0, open=True, kids=[])])]
    doc.edit("b", lambda p: pages.set_outline(p, tree))
    o = pages.outline(doc.pdf())
    assert o[0]["title"] == "فصل" and o[0]["page"] == 1 and abs(o[0]["top"] - 100) < 1 and o[0]["kids"][0]["page"] == 2


# ------------------------------------------------------------------------ redaction

def everything(path):
    """All decoded bytes and all extractable text of a file."""
    out = path.read_bytes()
    with pikepdf.open(path) as p:
        for o in p.objects:
            if isinstance(o, pikepdf.Stream):
                try:
                    out += o.read_bytes()
                except pikepdf.PdfError:
                    pass
    return out


def test_redaction_removes_text(doc, job):
    r = doc.renderer.search(0, "12345")[0]["rects"]
    doc.edit("x", lambda p: tools.redact(p, {0: r}, job), [0])
    doc.forget_history()
    t = text(doc)
    assert "12345" not in t and "Secret account number" in t and "belongs to Sara" in t
    assert b"12345" not in everything(doc.rev.file)
    x0, y0, x1, y1 = r[0]
    assert doc.renderer.image(0, 1).getpixel((int((x0 + x1) / 2), int((y0 + y1) / 2)))[:3] == (0, 0, 0)
    assert [f.name for f in doc.dir.glob("*.pdf")] == [doc.rev.file.name]


def test_redaction_inside_form_and_image(doc, job):
    r = doc.renderer.search(2, "CONFIDENTIAL")[0]["rects"]
    doc.edit("x", lambda p: tools.redact(p, {2: r, 0: [[100, 260, 200, 300]]}, job), [0, 2])
    assert "CONFIDENTIAL" not in text(doc, 2) and "Inside form" in text(doc, 2)
    assert b"CONFIDENTIAL" not in everything(doc.rev.file)
    im = content.list_images(doc.pdf(), doc.pdf().pages[0])[0]
    xo = next(o for o in doc.pdf().objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image")
    px = np.array(pikepdf.PdfImage(xo).as_pil_image().convert("RGB"))
    k = px.shape[1] / 300
    assert px[int(30 * k), int(60 * k)].max() < 12 and px[int(150 * k), int(200 * k)].max() > 40


@pytest.mark.parametrize("seed", range(6))
def test_long_chains_of_edits_lose_nothing(doc, job, photo, seed):
    """Random sequences of every kind of page edit; text that was not targeted must survive each step."""
    import random
    rnd = random.Random(seed)
    photo = photo.resize((60, 40))

    def redact_bit(p):
        tools.redact(p, {0: [[300, 700, 320, 720]]}, job)

    def edit_heading(p):
        r = line(doc, "HEAD")["rect"]
        tools.replace_text(p, 0, [r], f"HEAD {rnd.random():.4f}", dict(size=12), (400, 40, None))
    doc.edit("h", lambda p: content.write_text(p, p.pages[0], "HEAD 0", dict(size=12), 400, 30), [0])
    acts = [redact_bit, edit_heading,
            lambda p: content.insert_image(p, p.pages[0], photo, (450, 700, 480, 720)),
            lambda p: content.edit_image(p, p.pages[0], 0, "transform", matrix=(1, 0, 0, 1, 1, 1)),
            lambda p: content.edit_image(p, p.pages[0], 0, "crop", rect=(0, 0, 595, 440)),
            lambda p: annots.add(p, p.pages[0], dict(kind="rect", rect=[400, 500, 450, 550])),
            lambda p: annots.flatten(p, p.pages[0]),
            lambda p: pages.furniture(p, [0], dict(slots={"bottom-left": "x"})),
            lambda p: pages.watermark(p, [0], dict(text="W", under=rnd.random() < .5)),
            lambda p: pages.rotate(p, [0], 360), lambda p: tools.compress(p, "light", job)]
    for _ in range(14):
        f = rnd.choice(acts)
        doc.edit("x", f, [0])
        t = text(doc)
        assert "Secret account number 12345 belongs to Sara" in t and "then ends here." in t and "HEAD" in t
        assert len(content.list_images(doc.pdf(), doc.pdf().pages[0])) >= 1


@pytest.mark.parametrize("producer", ["office", "browser"])
def test_edit_and_redact_embedded_subset_fonts(tmp_path, job, producer):
    """Files made by real programs: subset fonts, glyph ids instead of letters."""
    if producer == "office":
        import docx
        if not (convert.find_libreoffice() or convert.has_office("word")):
            pytest.skip("no office suite")
        w = docx.Document()
        w.add_paragraph("The patient code is QZX7781 and stays private.")
        w.add_paragraph("Another ordinary paragraph.")
        w.save(tmp_path / "a.docx")
        src = tmp_path / "a.docx"
    else:
        if not convert.find_browser():
            pytest.skip("no browser")
        src = tmp_path / "a.html"
        src.write_text("<p>The patient code is <b>QZX7781</b> and stays private.</p><p>Another ordinary paragraph.</p>", "utf-8")
    convert.any_to_pdf(src, tmp_path / "a.pdf", job)
    d = Document(tmp_path / "a.pdf")
    r = d.renderer.search(0, "QZX7781")[0]["rects"]
    assert d.edit("r", lambda p: tools.redact(p, {0: r}, job), [0]) == []          # precise, no image fallback
    t = text(d)
    assert "QZX" not in t and "7781" not in t and "The patient code is" in t and "stays private" in t
    l = line(d, "Another")
    st = d.renderer.style_at(0, l["rect"])
    d.edit("e", lambda p: tools.replace_text(p, 0, [l["rect"]], "Replaced", dict(size=st["size"]), (l["rect"][0], st["baseline"], None)), [0])
    assert "Another" not in text(d) and "Replaced" in text(d) and "stays private" in text(d)
    d.close()


def test_shared_resources_do_not_leak(tmp_path, job, photo):
    """Two pages listing the same image, drawn on one: redacting must drop the original."""
    photo.save(tmp_path / "p.png")
    convert.images_to_pdf([tmp_path / "p.png"], tmp_path / "p.pdf", job)
    d = Document(tmp_path / "p.pdf")

    def share(p):
        pages.blank(p, 1)
        p.pages[1].obj.Resources = p.pages[0].obj.Resources
    d.edit("s", share)
    w, h = d.renderer.sizes[0]
    d.edit("r", lambda p: tools.redact(p, {0: [[0, 0, w / 2, h]]}, job), [0])
    ims = [o for o in d.pdf().objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"]
    assert len(ims) == 1 and np.array(pikepdf.PdfImage(ims[0]).as_pil_image().convert("RGB"))[:, :250].max() < 5
    d.close()


def test_redaction_removes_annotation_under_it(doc, job):
    doc.edit("a", lambda p: annots.add(p, p.pages[1], dict(kind="note", rect=[400, 100], contents="hidden secret")), [1])
    doc.edit("x", lambda p: tools.redact(p, {1: [[390, 90, 440, 140]]}, job), [1])
    assert b"hidden secret" not in everything(doc.rev.file)


def test_unknown_encoding_falls_back_to_image(doc, job, monkeypatch):
    monkeypatch.setattr(content.Editor, "_font", lambda *a: None)
    r = doc.renderer.search(0, "12345")[0]["rects"]
    assert doc.edit("x", lambda p: tools.redact(p, {0: r}, job), [0]) == [0]
    assert text(doc) == "" and "12345".encode() not in everything(doc.rev.file)


# ------------------------------------------------------------------ saving and safety

def test_save_never_overwrites_silently(doc, sample, tmp_path):
    orig = sample.read_bytes()
    doc.edit("r", lambda p: pages.rotate(p, [0], 90), [0])
    assert doc.dirty
    with pytest.raises(PdfError):
        doc.save()
    assert sample.read_bytes() == orig
    other = tmp_path / "نسخة.pdf"
    doc.save(str(other))
    assert not doc.dirty and sample.read_bytes() == orig and doc.name == "نسخة.pdf"
    e = Document(other)
    assert e.renderer.sizes[0] == (842, 595) and text(e) == text(doc)
    e.close()
    doc.go(0)
    assert doc.dirty
    doc.save()
    assert not doc.dirty


def test_failed_edit_leaves_document_intact(doc):
    before = doc.rev.file.read_bytes()

    def boom(p):
        pages.delete(p, [0])
        raise ValueError("x")
    with pytest.raises(ValueError):
        doc.edit("x", boom)
    assert doc.rev.file.read_bytes() == before and doc.renderer.count == 3 and not doc.dirty


def test_undo_redo_and_branch(doc):
    for n in range(3):
        doc.edit(f"e{n}", lambda p: pages.blank(p, 0))
    doc.go(1)
    assert doc.renderer.count == 4 and doc.state()["redo"] == "e1"
    doc.edit("new", lambda p: pages.blank(p, 0))
    assert doc.state()["history"] == ["Open", "e0", "new"] and doc.state()["redo"] is None


def test_crash_recovery(sample):
    d = Document(sample)
    d.edit("r", lambda p: pages.delete(p, [0]))
    d._drop_open()                                           # simulate the process dying
    item = next(x for x in document.recoverable() if x["folder"] == d.id)
    r = document.recover(item)
    assert r.renderer.count == 2 and r.dirty and r.path == d.path
    r.close()


# ------------------------------------------------------------------------- security

def test_passwords_and_permissions(doc, tmp_path):
    enc = tools.encryption("كلمة", "owner", dict(edit=False, copy=False))
    doc.pending_encryption = ("owner", enc)
    doc.edit("p", lambda p: None, [])
    out = tmp_path / "p.pdf"
    doc.save(str(out))
    assert b"Secret" not in everything_raw(out)
    with pytest.raises(NeedPassword):
        Document(out)
    with pytest.raises(NeedPassword):
        Document(out, "bad")
    u = Document(out, "كلمة")
    assert not u.owner and not u.allow["copy"] and "Secret" in text(u)
    with pytest.raises(PdfError):
        u.edit("x", lambda p: pages.rotate(p, [0], 90))
    with pytest.raises(NeedPassword):
        u.unlock("كلمة")
    u.unlock("owner")
    u.edit("x", lambda p: pages.rotate(p, [0], 90))
    assert b"Secret" not in everything_raw(u.rev.file)      # working copies stay encrypted
    u.save(overwrite=True)
    v = Document(out, "كلمة")                               # user password survives an owner edit
    v.close()
    u.pending_encryption = (None, False)
    u.edit("rm", lambda p: None, [])
    u.save()
    w = Document(out)
    assert not w.encrypted
    w.close()
    u.close()


def everything_raw(p):
    return Path(p).read_bytes()


def test_metadata(doc):
    doc.edit("m", lambda p: tools.set_metadata(p, dict(title="عنوان", author="A", subject="", keywords="k")), [])
    m = tools.get_metadata(doc.pdf())
    assert m["title"] == "عنوان" and m["author"] == "A"
    doc.edit("rm", lambda p: tools.remove_metadata(p), [])
    m = tools.get_metadata(doc.pdf())
    assert not m["title"] and not m["producer"] and not m["xmp"]


def test_attachments(doc, tmp_path):
    f = tmp_path / "مرفق.txt"
    f.write_text("hello")
    doc.edit("a", lambda p: tools.attach(p, f), [])
    a = tools.attachments(doc.pdf())
    assert a[0]["file"] == "مرفق.txt" and a[0]["size"] == 5


def test_compress(tmp_path, job):
    rng = np.random.default_rng(1)
    base = np.array(Image.fromarray(rng.integers(0, 255, (60, 80, 3), np.uint8)).resize((2400, 1800), Image.BICUBIC))
    im = Image.fromarray(base)
    im.save(tmp_path / "b.png")
    convert.images_to_pdf([tmp_path / "b.png"], tmp_path / "b.pdf", job, "a4")
    d = Document(tmp_path / "b.pdf")
    n0 = d.rev.file.stat().st_size
    d.edit("c", lambda p: tools.compress(p, "balanced", job), **tools.OPTIMISE)
    assert d.rev.file.stat().st_size < n0 / 5 and d.renderer.count == 1
    d.close()


def test_repair(sample, tmp_path):
    raw = sample.read_bytes()
    bad = tmp_path / "bad.pdf"
    k = raw.rindex(b"xref", 0, raw.rindex(b"startxref"))
    bad.write_bytes(raw[:k])                                  # no xref, no trailer
    n, notes = tools.repair(bad, tmp_path / "ok.pdf")
    assert n == 3
    d = Document(tmp_path / "ok.pdf")
    assert "Secret" in text(d)
    d.close()
    (tmp_path / "junk.pdf").write_bytes(os.urandom(5000))
    with pytest.raises(PdfError):
        tools.repair(tmp_path / "junk.pdf", tmp_path / "z.pdf")
    assert not (tmp_path / "z.pdf").exists()
    for content_ in (os.urandom(5000), b"", raw[:200]):
        (tmp_path / "junk.pdf").write_bytes(content_)
        with pytest.raises(PdfError):
            Document(tmp_path / "junk.pdf")


# --------------------------------------------------------------------------- compare

def test_compare(doc, sample, job):
    e = Document(sample)
    r = line(e, "Secret")
    e.edit("t", lambda p: tools.replace_text(p, 0, [r["rect"]], "Secret account number 99999 belongs to Sara",
                                             dict(size=14), (72, 72, None)), [0])
    e.edit("b", lambda p: pages.blank(p, 1))
    out = compare.compare(doc.renderer, e.renderer, job)
    assert [(x["a"], x["b"], x["status"]) for x in out] == [
        (0, 0, "text"), (None, 1, "added"), (1, 2, "same"), (2, 3, "same")]
    assert out[0]["changes"] == [dict(old="12345", new="99999")]
    e.close()


# ------------------------------------------------------------------------ conversion

def test_docx_export(doc, tmp_path, job):
    import docx
    doc.edit("t", lambda p: content.write_text(p, p.pages[2], ARABIC, dict(size=16), 60, 300, 480), [2])
    convert.to_docx(doc.pdf(), doc.renderer, [0, 1, 2], tmp_path / "o.docx", job)
    d = docx.Document(tmp_path / "o.docx")
    t = "\n".join(p.text for p in d.paragraphs)
    assert "Secret account number" in t and ARABIC in t
    assert "first line of a paragraph that goes on for a while and continues" in t
    assert d.tables[0].cell(2, 1).text == "cell 21" and len(d.inline_shapes) == 1
    ar = next(p for p in d.paragraphs if "مرحبا" in p.text)
    assert "w:bidi" in ar._p.xml and "w:rtl" in ar._p.xml


def test_text_and_image_export(doc, tmp_path, job):
    convert.to_text(doc.renderer, [0], tmp_path / "o.txt", job)
    assert "Secret account" in (tmp_path / "o.txt").read_text("utf-8-sig")
    out = convert.to_images(doc.renderer, [0, 2], tmp_path / "صور", "p", "jpg", 150, job)
    assert Image.open(out[0]).size == (1240, 1755) or abs(Image.open(out[0]).width - 1240) < 3


def test_images_to_pdf(tmp_path, job, photo):
    photo.save(tmp_path / "a.jpg", quality=90)
    Image.new("RGBA", (100, 80), (255, 0, 0, 128)).save(tmp_path / "b.png")
    convert.images_to_pdf([tmp_path / "a.jpg", tmp_path / "b.png"], tmp_path / "o.pdf", job)
    d = Document(tmp_path / "o.pdf")
    assert d.renderer.count == 2 and (tmp_path / "a.jpg").read_bytes()[:-2] in everything(tmp_path / "o.pdf")
    d.close()


@pytest.mark.parametrize("engine", ["libreoffice", "builtin"])
def test_office_and_html_to_pdf(tmp_path, job, engine, monkeypatch):
    import docx
    import openpyxl
    import pptx
    if engine == "builtin":
        monkeypatch.setattr(convert, "find_libreoffice", lambda: None)
        if not convert.find_browser():
            pytest.skip("no Chromium-based browser")
    elif not (convert.find_libreoffice() or convert.has_office("word")):
        pytest.skip("no office suite")
    d = docx.Document()
    d.add_paragraph("Hello مرحبا")
    d.save(tmp_path / "a.docx")
    wb = openpyxl.Workbook()
    wb.active["A1"] = "Cell مرحبا"
    wb.save(tmp_path / "a.xlsx")
    pr = pptx.Presentation()
    pr.slides.add_slide(pr.slide_layouts[0]).shapes.title.text = "Slide title"
    pr.save(tmp_path / "a.pptx")
    (tmp_path / "صفحة a.html").write_text("<p>Web page</p>", "utf-8")
    for f, want in [("a.docx", "Hello"), ("a.xlsx", "Cell"), ("a.pptx", "Slide title"), ("صفحة a.html", "Web page")]:
        if engine == "builtin" and f == "a.pptx":
            with pytest.raises(PdfError):
                convert.any_to_pdf(tmp_path / f, tmp_path / "o.pdf", job)
            continue
        if f.endswith("html") and not convert.find_browser():
            continue
        convert.any_to_pdf(tmp_path / f, tmp_path / "o.pdf", job)
        r = Document(tmp_path / "o.pdf")
        assert want in text(r)
        r.close()


# ------------------------------------------------------------------------------- OCR

@pytest.mark.skipif(not ocr.find_tesseract(), reason="Tesseract not installed")
@pytest.mark.skipif(not features.check("raqm"), reason="Pillow cannot draw the Arabic test page here")
def test_ocr_arabic_english(tmp_path, job):
    im = scan_image([("Annual report for the emergency department", False), ("هذا تقرير سنوي عن قسم الطوارئ", True),
                     ("عدد المرضى في المستشفى كبير", True), ("Total patients 4821", False)])
    im.save(tmp_path / "s.png", dpi=(200, 200))
    convert.images_to_pdf([tmp_path / "s.png"], tmp_path / "s.pdf", job)
    d = Document(tmp_path / "s.pdf")
    before = np.array(d.renderer.image(0, 1)).astype(int)
    res = d.edit("o", lambda p: ocr.ocr_document(p, d.renderer, [0], ["ara", "eng"], job), [0])
    assert res["done"] == 1 and res["words"] > 10
    t = text(d)
    assert "emergency department" in t and "4821" in t
    assert "هذا تقرير سنوي عن قسم" in t and "عدد المرضى في المستشفى" in t
    hit = d.renderer.search(0, "المستشفى")[0]["rects"][0]
    k = 72 / 200
    assert abs(hit[1] - (200 + 92 * 2) * k) < 15
    assert np.abs(np.array(d.renderer.image(0, 1)).astype(int) - before).max() <= 2       # scan unchanged
    again = d.edit("o", lambda p: ocr.ocr_document(p, d.renderer, [0], ["eng"], job), [0])
    assert again["skipped"] == 1
    d.close()


# ---------------------------------------------------------------------- jobs, volume

def test_cancel_leaves_document(doc):
    j = jobs.Quiet()
    j.cancel()
    with pytest.raises(Cancelled):
        doc.edit("c", lambda p: tools.compress(p, "small", j))
    assert not doc.dirty and doc.renderer.count == 3


def test_large_document(tmp_path):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "big.pdf"))
    for i in range(2000):
        for k in range(40):
            c.drawString(60, 780 - k * 18, f"Page {i} line {k} lorem ipsum dolor sit amet consectetur")
        c.showPage()
    c.save()
    t = time.time()
    d = Document(tmp_path / "big.pdf")
    opened = time.time() - t
    t = time.time()
    d.renderer.image(1500, 1.5)
    drawn = time.time() - t
    t = time.time()
    d.edit("a", lambda p: annots.add(p, p.pages[1500], dict(kind="rect", rect=[10, 10, 50, 50])), [1500])
    edited = time.time() - t
    print(f"2000 pages: open {opened:.2f}s, draw {drawn:.3f}s, edit {edited:.2f}s")
    assert opened < 10 and drawn < 1 and edited < 10
    d.close()
