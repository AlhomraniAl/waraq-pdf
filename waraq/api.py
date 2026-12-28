"""Everything the interface can ask for. Each public method is one endpoint."""
import base64
import logging
import os
import queue
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import APP_NAME, __version__, paths, store
from .engine import (NeedPassword, PdfError, annots, compare, content, convert, document, fonts, geom, jobs, ocr, pages,
                     tools)
from .engine.document import Document
from .engine.render import clean

log = logging.getLogger("waraq")
FILTERS = {
    "pdf": ("PDF documents", ["pdf"]),
    "image": ("Images", ["png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp"]),
    "office": ("Office documents", ["docx", "doc", "rtf", "odt", "xlsx", "xls", "ods", "csv", "pptx", "ppt", "odp"]),
    "word": ("Word documents", ["docx", "doc", "rtf", "odt"]),
    "excel": ("Excel workbooks", ["xlsx", "xls", "ods", "csv"]),
    "powerpoint": ("PowerPoint presentations", ["pptx", "ppt", "odp"]),
    "html": ("Web pages", ["html", "htm"]), "docx": ("Word document", ["docx"]), "txt": ("Text file", ["txt"]),
    "any": ("All files", ["*"]),
}


class Api:
    def __init__(self, shell):
        self.shell = shell
        self.docs = {}
        self.compares = {}
        self.events = queue.Queue()

    # ---------------------------------------------------------------- helpers

    def _d(self, id) -> Document:
        try:
            return self.docs[id]
        except KeyError:
            raise PdfError("That document is no longer open.")

    def _edit(self, id, label, fn, touched=None, need="edit", **kw):
        d = self._d(id)
        r = d.edit(label, fn, touched, need, **kw)
        return dict(state=d.state(), result=r)

    def _job(self, title, fn):
        return dict(job=jobs.start(title, fn, log.error).id)

    def _reg(self, d):
        self.docs[d.id] = d
        return d.state()

    # -------------------------------------------------------- app and settings

    def boot(self):
        return dict(app=APP_NAME, version=__version__, settings=store.load(), recovery=document.recoverable(self.docs),
                    languages=ocr.languages(), ocr=bool(ocr.find_tesseract()), signatures=store.signatures(),
                    open=[d.state() for d in self.docs.values()], native_drop=self.shell.native_drop)

    def fonts(self):
        return dict(families=fonts.families(), default=fonts.default_family())

    def settings(self, values):
        return store.update(**values)

    def view(self, path, view):
        store.remember_view(path, view)

    def poll(self):
        out = []
        while not self.events.empty():
            out.append(self.events.get())
        return out

    def capabilities(self):
        return dict(office={k: convert.has_office(k) for k in ("word", "excel", "powerpoint")},
                    libreoffice=bool(convert.find_libreoffice()), browser=bool(convert.find_browser()),
                    tesseract=bool(ocr.find_tesseract()), data=str(paths.data_dir()))

    def show_folder(self, path):
        self.shell.show_folder(path)

    # ---------------------------------------------------------------- dialogs

    def ask_open(self, types=("pdf",), multiple=False):
        return self.shell.open_files([FILTERS[t] for t in types], multiple)

    def ask_save(self, name, type="pdf"):
        p = self.shell.save_file(name, FILTERS[type])
        ext = "." + FILTERS[type][1][0]
        if p and type != "any" and not p.lower().endswith(ext):
            p += ext
        return p

    def ask_folder(self):
        return self.shell.pick_folder()

    # ------------------------------------------------------------- open / save

    def open(self, path, password=None):
        p = Path(path)
        if not p.is_file():
            raise PdfError(f"'{p.name}' was not found. It may have been moved or deleted.")
        for d in self.docs.values():
            if d.path and os.path.normcase(d.path) == os.path.normcase(str(p.resolve())):
                return d.state()
        st = self._reg(Document(p, password))
        store.touch_recent(st["path"])
        return st

    def open_data(self, name, data, password=None):
        """A file dropped into the window whose location Windows did not reveal."""
        return self._reg(Document(name=Path(name).name, data=base64.b64decode(data), password=password))

    def state(self, id):
        return self._d(id).state()

    def save(self, id, target=None, overwrite=False, ignore_disk=False):
        d = self._d(id)
        if not target and not ignore_disk and d.changed_on_disk():
            return dict(conflict=True)
        d.save(target, overwrite)
        store.touch_recent(d.path)
        return dict(state=d.state())

    def close(self, id):
        d = self.docs.pop(id, None)
        if d:
            d.close()

    def unlock(self, id, password):
        d = self._d(id)
        d.unlock(password)
        return dict(state=d.state())

    def recover(self, folder, password=None):
        item = next((x for x in document.recoverable(self.docs) if x["folder"] == folder), None)
        if not item:
            raise PdfError("That recovery copy no longer exists.")
        return self._reg(document.recover(item, password))

    def discard_recovery(self, folder):
        document.discard_recovery(folder)

    def go(self, id, position=None, by=0):
        d = self._d(id)
        d.go(d.pos + by if position is None else position)
        return dict(state=d.state())

    # ---------------------------------------------------------------- reading

    def text(self, id, page):
        d = self._d(id)
        return dict(allowed=d.allow["copy"], runs=[
            dict(t=clean(r["text"]), r=[round(v, 1) for v in r["rect"]], e=r["eol"]) for r in d.renderer.lines(page)])

    def search(self, id, query, start, case=False, whole=False):
        """Searches for up to 0.3 s, then hands back what it has so the window stays live."""
        r = self._d(id).renderer
        t, hits, i = time.time(), [], start
        while i < r.count and time.time() - t < 0.3 and len(hits) < 500:
            hits += [dict(page=i, **h) for h in r.search(i, query, case, whole)]
            i += 1
        return dict(hits=hits, next=i if i < r.count else None)

    def outline(self, id):
        return pages.outline(self._d(id).pdf())

    def links(self, id, page):
        d = self._d(id)
        with d.lock:
            pdf = d.pdf()
            p = pdf.pages[page]
            g, idx, names, out = geom.PageGeom(p), None, None, []
            for a in p.obj.get("/Annots") or []:
                try:
                    if str(a.get("/Subtype")) != "/Link":
                        continue
                    act = a.get("/A")
                    item = dict(rect=geom.rect(g.u2d, geom.norm([float(v) for v in a.Rect])))
                    if act is not None and str(act.get("/S")) == "/URI":
                        item["uri"] = str(act.URI)
                    else:
                        if idx is None:
                            idx, names = pages.page_index(pdf), pages._names(pdf)
                        dest = pages._dest_page(pdf, a.get("/Dest") if "/Dest" in a else act.get("/D"), names)
                        item["page"] = idx[dest[0].objgen]
                    out.append(item)
                except Exception:
                    continue
            return out

    def open_link(self, uri):
        if not uri.lower().startswith(("http://", "https://", "mailto:")):
            raise PdfError("This kind of link is blocked for safety.")
        self.shell.open_url(uri)

    # -------------------------------------------------------------- annotations

    def annots(self, id, page):
        d = self._d(id)
        with d.lock:
            return annots.read(d.pdf(), d.pdf().pages[page])

    def all_comments(self, id):
        d = self._d(id)
        with d.lock:
            out = []
            for i, p in enumerate(d.pdf().pages):
                if "/Annots" in p.obj:
                    out += [dict(page=i, **{k: a.get(k) for k in ("index", "nm", "kind", "contents", "author", "color", "rect")})
                            for a in annots.read(d.pdf(), p)]
            return out

    def annot_add(self, id, page, specs):
        for s in specs:
            if s["kind"] == "stamp":
                s["image"] = self._image(s)
            s.setdefault("author", store.load()["author"])
        return self._edit(id, "Add " + _label(specs[0]), lambda p: [annots.add(p, p.pages[page], s) for s in specs],
                          [page], "annotate")

    def annot_update(self, id, page, index, changes, nm=None):
        return self._edit(id, "Change annotation", lambda p: annots.update(p, p.pages[page], index, changes, nm),
                          [page], "annotate")

    def annot_delete(self, id, page, index, nm=None):
        return self._edit(id, "Delete annotation", lambda p: annots.delete(p, p.pages[page], index, nm), [page], "annotate")

    def erase(self, id, page, trail, radius):
        d = self._d(id)
        with d.lock:
            if not d.pdf().pages[page].obj.get("/Annots"):
                return dict(state=d.state(), result=0)
        return self._edit(id, "Erase", lambda p: annots.erase(p, p.pages[page], trail, radius), [page], "annotate")

    def flatten(self, id, pages_="all"):
        d = self._d(id)
        idx = pages.parse_ranges(pages_, d.renderer.count)
        return self._edit(id, "Flatten annotations", lambda p: sum(annots.flatten(p, p.pages[i]) for i in idx), idx)

    def _image(self, spec):
        if spec.get("signature"):
            return tools.open_image(store.signature_path(spec["signature"]))
        if spec.get("data"):
            return tools.open_image(base64.b64decode(spec["data"].split(",")[-1]))
        return tools.open_image(spec["path"])

    # ------------------------------------------------------- text and images

    def text_blocks(self, id, page, mode="paragraph"):
        d = self._d(id)
        runs = d.renderer.lines(page)
        blocks = convert.paragraphs(runs) if mode == "paragraph" else \
            [dict(text=clean(r["text"]), rect=r["rect"], lines=[r]) for r in runs]
        return [dict(text=b["text"], rect=b["rect"], lines=[x["rect"] for x in b["lines"]]) for b in blocks]

    def text_style(self, id, page, rect):
        st = self._d(id).renderer.style_at(page, rect)
        if st:
            st["font"], st["exact"] = fonts.match_family(st["font_name"])
        return st

    def text_replace(self, id, page, lines, text, style, x, baseline, width=None, move=(0, 0)):
        return self._edit(id, "Edit text" if text.strip() else "Delete text",
                          lambda p: tools.replace_text(p, page, lines, text, style, (x, baseline, width), move), [page])

    def text_add(self, id, page, text, style, x, y, width=None):
        def do(p):
            content.write_text(p, p.pages[page], text, style, x, y, width)
        return self._edit(id, "Add text", do, [page])

    def images(self, id, page):
        d = self._d(id)
        with d.lock:
            return content.list_images(d.pdf(), d.pdf().pages[page])

    def image_edit(self, id, page, index, action, matrix=None, rect=None, path=None):
        im = tools.open_image(path) if path else None

        def do(p):
            if not content.edit_image(p, p.pages[page], index, action, matrix, rect, im):
                raise PdfError("This image could not be changed.")
        return self._edit(id, action.capitalize() + " image", do, [page])

    def image_info(self, path):
        im = tools.open_image(path)
        return dict(width=im.width, height=im.height)

    def image_insert(self, id, page, path, rect):
        im = tools.open_image(path)
        return self._edit(id, "Insert image", lambda p: content.insert_image(p, p.pages[page], im, rect), [page])

    # --------------------------------------------------------------- signatures

    def signature_save(self, data=None, path=None, clean_background=False):
        im = tools.open_image(base64.b64decode(data.split(",")[-1]) if data else path).convert("RGBA")
        if clean_background:                              # photo or scan of ink on paper
            a = np.array(im).astype(float)
            lum = a[..., :3].mean(2)
            hi = np.percentile(lum, 85)
            a[..., 3] = np.clip((hi - 12 - lum) / max(hi * 0.35, 1), 0, 1) * 255
            im = Image.fromarray(a.astype(np.uint8))
        box = im.getchannel("A").getbbox()
        if not box:
            raise PdfError("The signature is empty.")
        im = im.crop(box)
        im.thumbnail((1600, 1600))
        store.save_signature(im)
        return store.signatures()

    def signature_delete(self, sid):
        store.signature_path(sid).unlink()
        return store.signatures()

    # -------------------------------------------------------------------- pages

    def page_op(self, id, op, idx=None, order=None, at=None, deg=0, n=1):
        d = self._d(id)
        count = d.renderer.count
        k = f" ({len(idx)})" if idx and len(idx) > 1 else ""
        if op == "rotate":
            return self._edit(id, "Rotate" + k, lambda p: pages.rotate(p, idx, deg), idx, "assemble")
        fn, label = {
            "delete": (lambda p: pages.delete(p, idx), "Delete pages" + k),
            "duplicate": (lambda p: pages.duplicate(p, idx), "Duplicate pages" + k),
            "reorder": (lambda p: pages.reorder(p, order), "Move pages"),
            "blank": (lambda p: pages.blank(p, count if at is None else at, n), "Insert blank page"),
        }[op]
        return self._edit(id, label, fn, None, "assemble")

    def insert_pages(self, id, path, at, ranges="all", password=None, replace=None):
        """Insert pages of another PDF; with replace=[indexes] those pages are removed first."""
        with document.open_pdf(path, password) as other:
            idx = pages.parse_ranges(ranges, len(other.pages))

            def do(p):
                pages.insert_from(p, other, at, idx)
                if replace:
                    pages.delete(p, [i + len(idx) if i >= at else i for i in replace])
                pages._drop_foreign_links(p)
            return self._edit(id, "Replace pages" if replace else "Insert pages", do, None, "assemble")

    def extract(self, id, ranges, target):
        d = self._d(id)
        d.require("copy")
        with d.lock:
            new = pages.extract(d.pdf(), pages.parse_ranges(ranges, d.renderer.count))
            document.atomic_write(target, lambda t: new.save(t))
        return target

    def split(self, id, mode, value, folder):
        d = self._d(id)
        d.require("copy")

        def run(job):
            with d.lock:
                plan = pages.split_plan(d.pdf(), mode, value)
                out = []
                for n, (suffix, idx) in enumerate(plan):
                    job.step(n, len(plan), suffix)
                    safe = "".join(c if c.isalnum() or c in " -_.," else "_" for c in suffix).strip()
                    t = convert.free_name(Path(folder) / f"{Path(d.name).stem} {safe}.pdf")
                    new = pages.extract(d.pdf(), idx)
                    document.atomic_write(t, lambda x: new.save(x))
                    out.append(str(t))
            return dict(files=out, folder=folder)
        return self._job("Splitting document", run)

    def merge(self, files, target):
        """files: [{path, password}]"""
        def run(job):
            src = []
            try:
                for f in files:
                    try:
                        src.append((Path(f["path"]).stem, document.open_pdf(f["path"], f.get("password"))))
                    except NeedPassword:
                        raise PdfError(f"'{Path(f['path']).name}' is protected. Open it, remove its password, then merge.")
                new = pages.merge(src, job)
                job.step(note="Saving")
                document.atomic_write(target, lambda t: new.save(t))
            finally:
                for _, p in src:
                    p.close()
            return dict(files=[target], open=target)
        return self._job("Merging files", run)

    def furniture(self, id, ranges, spec):
        d = self._d(id)
        idx = pages.parse_ranges(ranges, d.renderer.count)
        return self._job("Adding headers and footers", lambda job: self._edit(
            id, "Headers and footers", lambda p: pages.furniture(p, idx, spec, Path(d.name).stem, job), idx))

    def watermark(self, id, ranges, spec):
        idx = pages.parse_ranges(ranges, self._d(id).renderer.count)
        im = tools.open_image(spec["path"]) if spec.get("path") else None
        if im is None and not (spec.get("text") or "").strip():
            raise PdfError("Enter the watermark text or choose an image.")
        return self._job("Adding watermark", lambda job: self._edit(
            id, "Watermark", lambda p: pages.watermark(p, idx, spec, im, job), idx))

    def set_outline(self, id, tree):
        return self._edit(id, "Edit bookmarks", lambda p: pages.set_outline(p, tree), [])

    # ----------------------------------------------------------------- document

    def metadata(self, id):
        d = self._d(id)
        with d.lock:
            return {**tools.get_metadata(d.pdf()), "size": d.rev.file.stat().st_size, "path": d.path,
                    "encrypted": d.encrypted, "signed": d.signed}

    def set_metadata(self, id, values):
        return self._edit(id, "Edit properties", lambda p: tools.set_metadata(p, values), [])

    def remove_metadata(self, id):
        return self._edit(id, "Remove metadata", tools.remove_metadata, [])

    def attachments(self, id):
        d = self._d(id)
        with d.lock:
            return tools.attachments(d.pdf())

    def attach(self, id, path):
        return self._edit(id, "Attach file", lambda p: tools.attach(p, path), [])

    def detach(self, id, name):
        def do(p):
            del p.attachments[name]
        return self._edit(id, "Remove attachment", do, [])

    def attachment_save(self, id, name, target):
        d = self._d(id)
        with d.lock:
            data = d.pdf().attachments[name].get_file().read_bytes()
        document.atomic_write(target, lambda t: Path(t).write_bytes(data))
        return target

    def protect(self, id, user, owner, perms):
        d = self._d(id)
        enc = tools.encryption(user, owner, perms)
        with d.lock:
            d.require("edit")
            d.pending_encryption = (owner, enc)
            return self._edit(id, "Protect", lambda p: None, [])

    def unprotect(self, id):
        d = self._d(id)
        if not d.owner:
            raise PdfError("Enter the owner password first (Security > Unlock).")
        with d.lock:
            d.pending_encryption = (None, False)
            return self._edit(id, "Remove protection", lambda p: None, [])

    def redact(self, id, areas, color="#000000", label=""):
        d = self._d(id)
        ar = {int(k): v for k, v in areas.items() if v}

        def run(job):
            out = self._edit(id, "Redact", lambda p: tools.redact(p, ar, job, color, label), list(ar))
            d.forget_history()
            return dict(state=d.state(), result=out["result"])
        return self._job("Redacting", run)

    def compress(self, id, preset):
        d = self._d(id)

        def run(job):
            a = d.rev.file.stat().st_size
            self._edit(id, "Compress", lambda p: tools.compress(p, preset, job), **tools.OPTIMISE)
            b = d.rev.file.stat().st_size
            if b >= a:
                d.go(d.pos - 1)
                return dict(state=d.state(), before=a, after=a)
            return dict(state=d.state(), before=a, after=b)
        return self._job("Compressing", run)

    def ocr(self, id, ranges, langs, skip_text=True):
        d = self._d(id)
        idx = pages.parse_ranges(ranges, d.renderer.count)

        def run(job):
            r = self._edit(id, "Recognise text", lambda p: ocr.ocr_document(p, d.renderer, idx, langs, job, skip_text), idx)
            if not r["result"]["done"]:
                d.go(d.pos - 1)
            return dict(state=d.state(), result=r["result"])
        return self._job("Recognising text", run)

    def compare(self, a, b):
        da, db = self._d(a), self._d(b)

        def run(job):
            return dict(pages=compare.compare(da.renderer, db.renderer, job))
        return self._job("Comparing documents", run)

    # --------------------------------------------------------------- conversion

    def export(self, id, kind, target, ranges="all", dpi=150):
        d = self._d(id)
        d.require("copy")
        idx = pages.parse_ranges(ranges, d.renderer.count)

        def run(job):
            if kind == "docx":
                r = convert.to_docx(d.pdf(), d.renderer, idx, target, job)
                return dict(files=[target], text=r["text"])
            if kind == "txt":
                return dict(files=[convert.to_text(d.renderer, idx, target, job)])
            return dict(files=convert.to_images(d.renderer, idx, target, Path(d.name).stem, kind, int(dpi), job),
                        folder=target)
        return self._job("Exporting", run)

    def create(self, files, target, size="fit"):
        """Images are combined into one PDF; any other file is converted on its own."""
        def run(job):
            if all(Path(f).suffix.lower() in convert.IMAGE_EXT for f in files):
                convert.images_to_pdf(files, target, job, size)
                return dict(files=[target], open=target)
            r = convert.any_to_pdf(files[0], target, job)
            return dict(files=[target], open=target, engine=r["engine"])
        return self._job("Creating PDF", run)

    def repair(self, path, target, password=None):
        def run(job):
            job.step(0, 0, "Rebuilding the file")
            n, notes = tools.repair(path, target, password)
            return dict(files=[target], open=target, pages=n, notes=notes)
        return self._job("Repairing", run)

    def batch(self, files, action, folder, options=None):
        """Apply one action to many files. Originals are never changed."""
        o = options or {}

        def one(src, job, quiet):
            stem = Path(src).stem
            if action == "to_pdf":
                t = convert.free_name(Path(folder) / f"{stem}.pdf")
                convert.any_to_pdf(src, t, quiet)
                return t
            d = Document(src, o.get("password") or None)
            try:
                if action in ("png", "jpg"):
                    d.require("copy")
                    convert.to_images(d.renderer, range(d.renderer.count), Path(folder) / stem, stem, action,
                                      int(o.get("dpi") or 150), quiet)
                    return Path(folder) / stem
                if action in ("docx", "txt"):
                    d.require("copy")
                    t = convert.free_name(Path(folder) / f"{stem}.{action}")
                    rng = range(d.renderer.count)
                    convert.to_docx(d.pdf(), d.renderer, rng, t, quiet) if action == "docx" else \
                        convert.to_text(d.renderer, rng, t, quiet)
                    return t
                rng, kw = range(d.renderer.count), {}
                if action == "ocr":
                    fn = lambda p: ocr.ocr_document(p, d.renderer, rng, o["langs"], quiet)
                elif action == "compress":
                    fn, kw = (lambda p: tools.compress(p, o.get("preset", "balanced"), quiet)), tools.OPTIMISE
                elif action == "metadata":
                    fn = tools.remove_metadata
                elif action == "watermark":
                    fn = lambda p: pages.watermark(p, rng, dict(text=o["text"], angle=45, opacity=0.2), None, quiet)
                elif action == "numbers":
                    fn = lambda p: pages.furniture(p, rng, dict(slots={"bottom-center": "{page} / {pages}"},
                                                                style=dict(size=10)), stem, quiet)
                elif action == "protect":
                    d.pending_encryption = (o["owner"], tools.encryption(o.get("user"), o["owner"], {}))
                    fn = lambda p: None
                else:
                    raise PdfError(f"Unknown action {action}")
                d.edit(action, fn, **kw)
                t = convert.free_name(Path(folder) / f"{stem} {action}.pdf")
                d.save(str(t))
                return t
            finally:
                d.close()

        def run(job):
            ok, bad = [], []
            for n, f in enumerate(files):
                job.step(n, len(files), Path(f).name)

                class Sub(jobs.Job):                       # inner progress, outer cancel
                    def step(self, done=None, total=None, note=None):
                        if job._cancel.is_set():
                            self.cancel()
                        super().step(done, total, note)
                        job.note = Path(f).name + (f" ({done + 1}/{total})" if total and done is not None and done < total else "")
                        job._proc = self._proc
                sub = Sub("")
                orig = job.cancel
                job.cancel = lambda s=sub, o=orig: (o(), s.cancel())
                try:
                    ok.append(str(one(f, job, sub)))
                except PdfError as e:
                    bad.append(dict(file=Path(f).name, error=str(e)))
                finally:
                    job.cancel = orig
            return dict(files=ok, failed=bad, folder=folder)
        return self._job("Processing files", run)

    # -------------------------------------------------------------------- jobs

    def job(self, job):
        j = jobs.JOBS.get(job)
        if not j:
            raise PdfError("That task has ended.")
        return j.view()

    def job_cancel(self, job):
        if job in jobs.JOBS:
            jobs.JOBS[job].cancel()

    # ---------------------------------------------------------------- shutdown

    def dirty(self):
        return [d.name for d in self.docs.values() if d.dirty]

    def shutdown(self):
        for j in jobs.JOBS.values():
            j.cancel()
        for d in list(self.docs.values()):
            d.close(discard=not d.dirty)        # unsaved work stays for recovery
        import shutil
        shutil.rmtree(paths.data_dir() / "temp", ignore_errors=True)


def _label(s):
    return {"highlight": "highlight", "underline": "underline", "strikeout": "strikethrough", "ink": "drawing",
            "rect": "rectangle", "ellipse": "ellipse", "line": "line", "arrow": "arrow", "note": "comment",
            "text": "callout" if s.get("callout") else "text box",
            "stamp": "signature" if s.get("signature") else "picture"}.get(s["kind"], "annotation")
