"""Settings, recent files, favourites and signatures, all in one local folder."""
import json
import os
import threading
import time
import uuid

from . import paths

_lock = threading.RLock()
DEFAULTS = {
    "theme": "system", "ui_scale": 100, "author": "", "restore_session": True, "page_mode": "continuous",
    "shortcuts": {}, "toolbar": None, "session": [], "active": 0, "recent": [], "favorites": [],
    "views": {}, "recent_tools": [], "left_open": True, "right_open": True, "ocr_langs": ["eng"],
}


def _file():
    return paths.data_dir() / "settings.json"


def load():
    with _lock:
        try:
            data = json.loads(_file().read_text("utf-8"))
            return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}
        except (OSError, ValueError):
            return dict(DEFAULTS)


def update(**values):
    with _lock:
        s = load()
        s.update({k: v for k, v in values.items() if k in DEFAULTS})
        tmp = _file().with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, _file())
        return s


def touch_recent(path):
    with _lock:
        r = [x for x in load()["recent"] if x["path"] != path]
        update(recent=[dict(path=path, name=os.path.basename(path), time=time.time())] + r[:29])


def remember_view(path, view):
    with _lock:
        v = load()["views"]
        v.pop(path, None)
        v[path] = view
        while len(v) > 300:
            v.pop(next(iter(v)))
        update(views=v)


def signatures():
    return sorted((p.stem for p in paths.sub("signatures").glob("*.png")), reverse=True)


def signature_path(sid):
    p = paths.sub("signatures") / f"{sid}.png"
    if p.parent != paths.sub("signatures") or not p.is_file():
        raise FileNotFoundError(sid)
    return p


def save_signature(im):
    sid = f"{int(time.time())}-{uuid.uuid4().hex[:6]}"
    im.save(paths.sub("signatures") / f"{sid}.png")
    return sid
