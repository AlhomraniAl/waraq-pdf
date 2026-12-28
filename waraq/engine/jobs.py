"""Background work with progress and cancellation."""
import subprocess
import sys
import threading
import traceback
import uuid

from . import Cancelled, PdfError

JOBS = {}
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class Job:
    def __init__(self, title):
        self.id = uuid.uuid4().hex[:10]
        self.title, self.done, self.total, self.note = title, 0, 0, ""
        self.status, self.result, self.error, self.code = "running", None, None, None
        self._cancel = threading.Event()
        self._proc = None

    def step(self, done=None, total=None, note=None):
        """Report progress. Raises Cancelled when the user pressed Cancel."""
        if self._cancel.is_set():
            raise Cancelled()
        if done is not None:
            self.done = done
        if total is not None:
            self.total = total
        if note is not None:
            self.note = note

    def cancel(self):
        self._cancel.set()
        p = self._proc
        if p and p.poll() is None:
            p.kill()

    def run(self, cmd, timeout=600, **kw):
        """Run an external program that dies when the job is cancelled."""
        self.step()
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, **kw)
        try:
            out, err = self._proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.communicate()
            raise PdfError("The conversion took too long and was stopped.")
        code, self._proc = self._proc.returncode, None
        self.step()
        return code, out, err

    def view(self):
        return dict(id=self.id, title=self.title, done=self.done, total=self.total, note=self.note,
                    status=self.status, result=self.result, error=self.error, code=self.code)


class Quiet(Job):
    """A job nobody watches; used by tests and synchronous calls."""

    def __init__(self):
        super().__init__("")


def start(title, fn, log=None):
    job = Job(title)
    JOBS[job.id] = job
    for k in [k for k, j in JOBS.items() if j.status != "running"][:-20]:
        del JOBS[k]

    def work():
        try:
            job.result = fn(job)
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
        except PdfError as e:
            job.error, job.code, job.status = str(e), type(e).__name__, "failed"
        except MemoryError:
            job.error, job.status = "There was not enough memory to finish this.", "failed"
        except Exception as e:
            if log:
                log(traceback.format_exc())
            job.error, job.status = f"Something went wrong: {type(e).__name__}: {e}", "failed"
    threading.Thread(target=work, daemon=True).start()
    return job
