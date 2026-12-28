"""Start-up code, run against a stand-in for the Windows window library."""
import json
import re
import sys
import types
import urllib.request

from waraq import app, paths, selftest


def test_main_starts_serves_and_cleans_up(monkeypatch, sample):
    seen = {}

    class Event(list):
        def __iadd__(self, f):
            self.append(f)
            return self

    class Window:
        events = types.SimpleNamespace(closing=Event(), loaded=Event())

        def create_file_dialog(self, kind, allow_multiple=False, save_filename="", file_types=()):
            for t in file_types:                       # the format pywebview insists on
                assert re.match(r"^([\w ]+)\((\*(?:\.(?:\w+|\*))*(?:;\*\.\w+)*)\)$", t), t
            return {10: ("a.pdf",), 20: ("folder",), 30: "b.pdf"}[kind]

    def create_window(title, url, **kw):
        seen["url"] = url
        seen["window"] = Window()
        return seen["window"]

    def start(**kw):
        info = json.loads((paths.data_dir() / "running.json").read_text())
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def post(name, body):
            r = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/{name}", json.dumps(body).encode(), {"X-Key": info["key"]})
            return json.loads(opener.open(r).read())
        assert post("boot", {})["ok"]
        assert post("poll", {})["data"] == [{"open": str(sample)}]      # file given on the command line
        for t in ("pdf", "image", "any", "office"):
            assert post("ask_open", {"types": [t], "multiple": True})["data"] == ["a.pdf"]
        assert post("ask_open", {"types": ["office", "image"]})["data"] == ["a.pdf"]
        assert post("ask_save", {"name": "x", "type": "docx"})["data"] == "b.pdf.docx"
        assert post("ask_folder", {})["data"] == "folder"
        assert seen["window"].events.closing[0]() is True
        seen["window"].restore = seen["window"].show = lambda: None
        assert app._hand_over([str(sample)]) is True                   # a second launch reaches this one
        assert post("poll", {})["data"] == [{"open": str(sample)}]
        seen["ran"] = True
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(create_window=create_window, start=start))
    monkeypatch.setattr(sys, "argv", ["app", str(sample)])
    app.main()
    assert seen["ran"] and not (paths.data_dir() / "running.json").exists()


def test_self_test(tmp_path, monkeypatch):
    monkeypatch.setenv("WARAQ_DATA", str(tmp_path / "d"))
    assert selftest.run(tmp_path / "r.json") == 0, (tmp_path / "r.json").read_text("utf-8")
