"""An open document: revisions on disk, undo/redo, saving and crash recovery.

Every change produces a new complete PDF in a private working folder. The user's file is
only touched by save(). Undo is therefore always exact, and a crash loses nothing.
"""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pikepdf

from .. import paths
from . import NeedPassword, PdfError
from .render import Renderer

MAX_REVISIONS = 60
MAX_BYTES = 3 * 1024 ** 3


class Revision:
    def __init__(self, file, label, password, page_ver):
        self.file, self.label, self.password, self.page_ver = file, label, password, page_ver


def open_pdf(path, password=None):
    try:
        return pikepdf.open(str(path), password=password or "")
    except pikepdf.PasswordError:
        raise NeedPassword("Wrong password." if password else "This document is protected. Enter its password.")
    except (pikepdf.PdfError, OSError) as e:
        raise PdfError(f"This file could not be opened as a PDF ({e}). Try File > Repair a damaged PDF.") from e


def atomic_write(target, writer):
    """Write next to the target, check it, then swap it in, so a failure never damages the file."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="~wrq", suffix=".tmp", dir=target.parent)
    os.close(fd)
    try:
        writer(tmp)
        if os.path.getsize(tmp) == 0:
            raise PdfError("Nothing was written, so the file was left unchanged.")
        os.replace(tmp, target)
    except PermissionError as e:
        raise PdfError(f"'{target.name}' is open in another program or is read-only.") from e
    except OSError as e:
        raise PdfError(f"Could not write '{target.name}': {e.strerror or e}") from e
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Document:
    def __init__(self, source=None, password=None, name=None, data=None):
        self.id = uuid.uuid4().hex[:12]
        self.lock = threading.RLock()
        self.dir = paths.sub("work") / self.id
        self.dir.mkdir()
        self.path = str(Path(source).resolve()) if source else None
        self.name = name or (Path(source).name if source else "Untitled.pdf")
        self.overwrite_ok = False
        self.revs, self.pos, self.saved_file = [], 0, None
        self._pdf, self._renderer, self._n = None, None, 0
        self.pending_encryption = None
        try:
            first = self._file()
            if data is not None:
                first.write_bytes(data)
            else:
                shutil.copyfile(source, first)
            pdf = open_pdf(first, password)
            self.owner = not pdf.is_encrypted or bool(pdf.owner_password_matched)
            a = pdf.allow
            self.allow = dict(edit=self.owner or a.modify_other, annotate=self.owner or a.modify_annotation,
                              copy=self.owner or a.extract, print=self.owner or a.print_lowres,
                              assemble=self.owner or a.modify_assembly or a.modify_other)
            self.encrypted = pdf.is_encrypted
            self.signed = self._is_signed(pdf)
            self._pdf = pdf
            self._renderer = Renderer(first, password)
            self.revs = [Revision(first, "Open", password, ["0"] * self._renderer.count)]
            self.saved_file = first if source else None
            self._stamp()
            self._manifest()
        except OSError as e:
            self.close(discard=True)
            raise PdfError(f"Could not open '{self.name}': {e.strerror or e}") from e
        except Exception:
            self.close(discard=True)
            raise

    @staticmethod
    def _is_signed(pdf):
        try:
            return bool(int(pdf.Root.AcroForm.get("/SigFlags", 0)) & 1)
        except Exception:
            return False

    def _file(self):
        self._n += 1
        return self.dir / f"r{self._n}.pdf"

    def _stamp(self):
        try:
            s = os.stat(self.path) if self.path else None
            self.disk = (s.st_mtime_ns, s.st_size) if s else None
        except OSError:
            self.disk = None

    # -- state

    @property
    def rev(self):
        return self.revs[self.pos]

    @property
    def dirty(self):
        return self.rev.file != self.saved_file

    @property
    def renderer(self):
        r = self._renderer                    # no lock: pages keep drawing during long jobs
        if r is not None:
            return r
        with self.lock:
            if self._renderer is None:
                self._renderer = Renderer(self.rev.file, self.rev.password)
            return self._renderer

    def pdf(self):
        """The current revision, for reading or for mutation inside edit()."""
        if self._pdf is None:
            self._pdf = open_pdf(self.rev.file, self.rev.password)
        return self._pdf

    def state(self):
        r = self.renderer
        return dict(id=self.id, name=self.name, path=self.path, rev=self.rev.file.stem, dirty=self.dirty,
                    pages=[[w, h, v] for (w, h), v in zip(r.sizes, self.rev.page_ver)],
                    undo=self.revs[self.pos].label if self.pos else None,
                    redo=self.revs[self.pos + 1].label if self.pos + 1 < len(self.revs) else None,
                    history=[x.label for x in self.revs], position=self.pos,
                    allow=self.allow, owner=self.owner, encrypted=self.encrypted, signed=self.signed,
                    size=self.rev.file.stat().st_size, needs_overwrite_ok=bool(self.path) and not self.overwrite_ok)

    def require(self, what):
        if not self.allow[what]:
            raise PdfError("The author restricted this document. Enter the owner password under "
                           "Security > Unlock to make this change.")

    # -- editing

    def edit(self, label, fn, touched=None, need="edit", **save_opts):
        """Run fn(pdf) and commit the result as a new revision.

        touched: page indexes whose appearance changed, or None when the page list may differ.
        """
        self.require(need)
        with self.lock:
            out = self._file()
            try:
                result = fn(self.pdf())
                password, enc = self.rev.password, True if self.pdf().is_encrypted else False
                if self.pending_encryption is not None:
                    password, enc = self.pending_encryption
                opts = dict(object_stream_mode=pikepdf.ObjectStreamMode.preserve, compress_streams=True)
                opts.update(save_opts)
                self.pdf().save(str(out), encryption=enc, **opts)
                new_pdf = open_pdf(out, password)
                new_r = Renderer(out, password)
            except BaseException:
                self._drop_open()                 # the in-memory copy may be half changed
                out.unlink(missing_ok=True)
                raise
            finally:
                self.pending_encryption = None
            old = self.rev.page_ver
            ver = out.stem
            if touched is None or len(old) != new_r.count:
                pv = [ver] * new_r.count
            else:
                t = set(touched)
                pv = [ver if i in t else v for i, v in enumerate(old)]
            self._drop_open()
            for r in self.revs[self.pos + 1:]:
                self._unlink(r)
            self.revs = self.revs[:self.pos + 1] + [Revision(out, label, password, pv)]
            self.pos += 1
            self._pdf, self._renderer = new_pdf, new_r
            self.encrypted = new_pdf.is_encrypted
            self._trim()
            self._manifest()
            return result

    def _drop_open(self):
        if self._pdf is not None:
            self._pdf.close()
            self._pdf = None
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None

    def _unlink(self, r):
        if r.file != self.saved_file:
            r.file.unlink(missing_ok=True)

    def _trim(self):
        while len(self.revs) > 2 and (len(self.revs) > MAX_REVISIONS or
                                      sum(r.file.stat().st_size for r in self.revs) > MAX_BYTES):
            if self.pos == 0:
                break
            self._unlink(self.revs.pop(0))
            self.pos -= 1

    def go(self, pos):
        with self.lock:
            if not 0 <= pos < len(self.revs) or pos == self.pos:
                return
            self._drop_open()
            self.pos = pos
            self.encrypted = self.pdf().is_encrypted
            self._manifest()

    def forget_history(self):
        """After a redaction the earlier revisions still hold the secret; delete them."""
        with self.lock:
            keep = self.rev
            for r in self.revs:
                if r is not keep:
                    r.file.unlink(missing_ok=True)
            self.saved_file = None
            self.revs, self.pos = [keep], 0
            self._manifest()

    # -- saving

    def changed_on_disk(self):
        if not self.path or not self.disk or not os.path.exists(self.path):
            return False
        s = os.stat(self.path)
        return (s.st_mtime_ns, s.st_size) != self.disk

    def save(self, target=None, overwrite=False):
        """Writes to target, or to the original file once overwriting has been approved."""
        with self.lock:
            same = target is None or (self.path and os.path.normcase(os.path.abspath(target)) ==
                                      os.path.normcase(self.path))
            if same:
                if not self.path:
                    raise PdfError("Choose where to save this document.")
                if not (self.overwrite_ok or overwrite):
                    raise PdfError("Saving would overwrite the original, which has not been approved.")
                target = self.path
            elif os.path.exists(target) and not overwrite:
                raise PdfError(f"'{Path(target).name}' already exists.")
            atomic_write(target, lambda tmp: shutil.copyfile(self.rev.file, tmp))
            old = self.saved_file
            self.path, self.name = str(Path(target).resolve()), Path(target).name
            self.saved_file, self.overwrite_ok = self.rev.file, True
            if old and old not in [r.file for r in self.revs]:
                old.unlink(missing_ok=True)
            self._stamp()
            self._manifest()

    def unlock(self, password):
        """Raise a restricted document to owner rights."""
        with self.lock:
            pdf = open_pdf(self.rev.file, password)
            if not pdf.owner_password_matched:
                pdf.close()
                raise NeedPassword("That is not the owner password.")
            self._drop_open()
            self._pdf, self.owner = pdf, True
            self.rev.password = password
            self.allow = {k: True for k in self.allow}

    # -- recovery

    def _manifest(self):
        info = dict(name=self.name, path=self.path, file=self.rev.file.name, dirty=self.dirty,
                    encrypted=self.encrypted, time=time.time(), pid=os.getpid())
        tmp = self.dir / "manifest.tmp"
        tmp.write_text(json.dumps(info), "utf-8")
        os.replace(tmp, self.dir / "manifest.json")

    def close(self, discard=True):
        with self.lock:
            self._drop_open()
            if discard:
                shutil.rmtree(self.dir, ignore_errors=True)


def recoverable(active=()):
    """Unsaved work left behind by an earlier run. Folders of documents open now are skipped."""
    out = []
    for d in paths.sub("work").iterdir():
        if d.name in active:
            continue
        try:
            info = json.loads((d / "manifest.json").read_text("utf-8"))
            f = d / info["file"]
            if info["dirty"] and f.exists():
                out.append(dict(folder=d.name, name=info["name"], path=info["path"], time=info["time"],
                                encrypted=info["encrypted"], file=str(f)))
                continue
        except (OSError, ValueError, KeyError):
            pass
        shutil.rmtree(d, ignore_errors=True)
    return sorted(out, key=lambda x: -x["time"])


def discard_recovery(folder):
    if Path(folder).name == folder:
        shutil.rmtree(paths.sub("work") / folder, ignore_errors=True)


def recover(item, password=None):
    doc = Document(source=item["file"], password=password, name=item["name"])
    doc.path = item["path"]
    doc.saved_file = None            # it is unsaved work by definition
    doc._stamp()
    doc._manifest()
    discard_recovery(item["folder"])
    return doc


def fingerprint(path):
    return hashlib.sha1(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
