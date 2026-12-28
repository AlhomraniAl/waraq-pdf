"""Starts the engine and opens the application window."""
import ctypes
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import urllib.request
import webbrowser

from . import APP_NAME, paths
from .api import Api
from .server import Server

log = logging.getLogger("waraq")
OPEN, FOLDER, SAVE = 10, 20, 30          # same numbers in pywebview 5 and 6, whose names for them differ


class WindowShell:
    """pywebview window using the WebView2 runtime that ships with Windows."""
    native_drop = True
    needs_eval = True

    def __init__(self):
        self.window = None

    @staticmethod
    def _filter(f):
        name = "".join(c for c in f[0] if c.isalnum() or c == " ")
        return f"{name} ({';'.join('*.' + e if e != '*' else '*.*' for e in f[1])})"

    def open_files(self, filters, multiple):
        extra = [("Supported files", [e for f in filters for e in f[1]])] if len(filters) > 1 else []
        r = self.window.create_file_dialog(OPEN, allow_multiple=multiple,
                                           file_types=tuple(self._filter(f) for f in extra + filters))
        return list(r or [])

    def save_file(self, name, filt):
        r = self.window.create_file_dialog(SAVE, save_filename=name, file_types=(self._filter(filt),))
        return (r if isinstance(r, str) else r[0]) if r else None

    def pick_folder(self):
        r = self.window.create_file_dialog(FOLDER)
        return r[0] if r else None

    def show_folder(self, path):
        if sys.platform == "win32":
            if os.path.isdir(path):
                os.startfile(path)
            else:
                subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')

    def open_url(self, url):
        webbrowser.open(url)


def _setup_logging():
    h = logging.handlers.RotatingFileHandler(paths.sub("logs") / "waraq.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger("waraq").addHandler(h)


def _hand_over(files):
    """If the app is already running, give it the files and leave."""
    try:
        info = json.loads((paths.data_dir() / "running.json").read_text("utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/external", method="POST",
                                     data=json.dumps(dict(files=files)).encode(), headers={"X-Key": info["key"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return json.loads(opener.open(req, timeout=2).read())["ok"]
    except Exception:
        return False


def _message(text):
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)
    else:
        print(text, file=sys.stderr)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        from .selftest import run
        sys.exit(run(sys.argv[2]))
    _setup_logging()
    files = [os.path.abspath(a) for a in sys.argv[1:] if os.path.isfile(a)]
    if _hand_over(files):
        return
    try:
        import webview
    except ImportError:
        return _message("The window component (pywebview) is missing. Reinstall the application.")
    shell = WindowShell()
    api = Api(shell)
    server = Server(api).start()
    run_file = paths.data_dir() / "running.json"
    run_file.write_text(json.dumps(dict(port=server.port, key=server.token)), "utf-8")

    def external(files):
        for f in files:
            api.events.put(dict(open=f))
        if shell.window:
            shell.window.restore()
            shell.window.show()
    api.external = external
    for f in files:
        api.events.put(dict(open=f))
    win = shell.window = webview.create_window(APP_NAME, server.url, width=1360, height=880, min_size=(900, 600),
                                               text_select=True, background_color="#f3f4f6")

    def on_closing():
        dirty = api.dirty()
        if dirty and sys.platform == "win32":
            names = "\n".join("  " + n for n in dirty[:8])
            r = ctypes.windll.user32.MessageBoxW(
                None, f"These documents have unsaved changes:\n\n{names}\n\nClose anyway? A recovery copy is kept, "
                "and you will be offered it next time.", APP_NAME, 0x4 | 0x30 | 0x100 | 0x40000)
            return r == 6
        return True

    def on_loaded():
        """Files dropped from Explorer carry their real path only on this side of the bridge."""
        def drop(e):
            for f in e.get("dataTransfer", {}).get("files", []):
                p = f.get("pywebviewFullPath")
                if p:
                    api.events.put(dict(drop=p))
        try:
            from webview.dom import DOMEventHandler
            win.dom.document.events.drop += DOMEventHandler(drop, True, False)
        except Exception:
            log.exception("drag and drop unavailable")
    win.events.closing += on_closing
    win.events.loaded += on_loaded
    try:
        webview.start(gui="edgechromium" if sys.platform == "win32" else None, private_mode=True)
    except Exception as e:
        log.exception("window")
        _message("The window could not be opened. The Microsoft Edge WebView2 Runtime may be missing; install it from "
                 f"microsoft.com and try again.\n\n{e}")
    finally:
        run_file.unlink(missing_ok=True)
        api.shutdown()


if __name__ == "__main__":
    main()
