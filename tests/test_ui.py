"""Drives the real interface in Chromium, the engine behind WebView2."""
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request

import pytest
from conftest import ARABIC, scan_image

from waraq import store
from waraq.api import Api
from waraq.engine import annots, convert, document, jobs
from waraq.engine.document import Document
from waraq.engine.render import clean
from waraq.server import Server

pw = pytest.importorskip("playwright.sync_api")


class FakeShell:
    """Answers file dialogs from a list instead of showing them."""
    native_drop = False
    needs_eval = False

    def __init__(self):
        self.answers, self.urls, self.shown = [], [], []

    def open_files(self, filters, multiple):
        a = self.answers.pop(0)
        return [str(x) for x in (a if isinstance(a, list) else [a])]

    def save_file(self, name, filt):
        return str(self.answers.pop(0))

    def pick_folder(self):
        return str(self.answers.pop(0))

    def show_folder(self, p):
        self.shown.append(p)

    def open_url(self, u):
        self.urls.append(u)


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        kw = dict(executable_path=os.environ["WARAQ_BROWSER"]) if os.environ.get("WARAQ_BROWSER") else {}
        b = p.chromium.launch(args=["--no-sandbox"] if os.name != "nt" else [], **kw)
        yield b
        b.close()


class Ui:
    def __init__(self, browser, dark=False):
        self.shell = FakeShell()
        self.api = Api(self.shell)
        self.server = Server(self.api).start()
        self.ctx = browser.new_context(viewport=dict(width=1360, height=860), color_scheme="dark" if dark else "light")
        self.p = self.ctx.new_page()
        self.errors = []
        self.p.on("pageerror", lambda e: self.errors.append(str(e)))
        self.p.on("console", lambda m: self.errors.append(m.text) if m.type == "error" and "404" not in m.text else None)
        self.p.goto(self.server.url)
        self.wait("window.waraq && waraq.fonts")

    def run(self, cmd):
        self.p.evaluate("c => { waraq.run(c) }", cmd)

    def open(self, path):
        self.p.evaluate("p => waraq.open(p)", str(path))
        self.p.wait_for_selector(".page img")
        self.p.wait_for_selector(".txt span", state="attached")

    @property
    def d(self):
        return self.api.docs[self.p.evaluate("waraq.doc.id")]

    def pt(self, x, y, page=0):
        """Screen position of a point on a page."""
        return self.p.evaluate("""([i,x,y]) => { const p = waraq.pane, r = p.pages.get(i).el.getBoundingClientRect();
                                  return [r.left + x * p.px, r.top + y * p.px]; }""", [page, x, y])

    def drag(self, a, b, page=0, steps=8):
        self.p.mouse.move(*self.pt(*a, page))
        self.p.mouse.down()
        self.p.mouse.move(*self.pt(*b, page), steps=steps)
        self.p.mouse.up()

    def click(self, x, y, page=0):
        self.p.mouse.click(*self.pt(x, y, page))

    def until(self, fn, what="", t=10):
        end = time.time() + t
        while time.time() < end:
            if fn():
                return
            self.p.wait_for_timeout(40)
        toasts = self.p.locator('.toast').all_inner_texts()
        raise AssertionError(f"timed out: {what} {toasts} {self.errors}")

    def edits(self, n):
        self.until(lambda: self.d.pos == n, f"revision {n}, at {self.d.pos}")
        self.wait("r => waraq.doc.st.rev === r", arg=self.d.rev.file.stem)

    def wait(self, js, arg=None):
        """Like Playwright's wait_for_function, which the app's own security policy rightly blocks."""
        self.until(lambda: self.p.evaluate(js, arg) if arg is not None else self.p.evaluate(f"() => !!({js})"), js)

    def press_main(self, label):
        self.p.locator(".dlg").last.get_by_role("button", name=label, exact=True).click()

    def stop(self):
        self.ctx.close()
        self.server.shutdown()
        self.api.shutdown()


def clean_slate():
    (document.paths.data_dir() / "settings.json").unlink(missing_ok=True)
    shutil.rmtree(document.paths.data_dir() / "work", ignore_errors=True)


@pytest.fixture
def ui(browser):
    clean_slate()
    u = Ui(browser)
    yield u
    u.stop()
    assert u.errors == []


def ann(u, i=0):
    return annots.read(u.d.pdf(), u.d.pdf().pages[i])


def body(u, i=0):
    return clean(" ".join(r["text"] for r in u.d.renderer.lines(i)))


def test_server_refuses_strangers(ui):
    def post(path, headers):
        r = urllib.request.Request(f"http://127.0.0.1:{ui.server.port}{path}", b"{}", headers)
        try:
            return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r).status
        except urllib.error.HTTPError as e:
            return e.code
    assert post("/api/boot", {"X-Key": ui.server.token}) == 200
    assert post("/api/boot", {}) == 403
    assert post("/api/boot", {"X-Key": "x"}) == 403
    assert post("/api/boot", {"Cookie": f"wk={ui.server.token}"}) == 403
    assert post("/api/boot", {"X-Key": ui.server.token, "Host": "evil.example"}) == 403


def test_reading(ui, sample):
    ui.open(sample)
    ui.wait("document.querySelectorAll('.th img').length === 3")
    ui.run("next")
    ui.wait("waraq.pane.cur === 1")
    assert ui.p.input_value("#pageBox") == "2"
    for m in ("single", "two", "continuous"):
        ui.run(m)
    ui.run("fitPage")
    z = ui.p.evaluate("waraq.pane.zoom")
    ui.run("zoomIn")
    assert ui.p.evaluate("waraq.pane.zoom") == pytest.approx(z * 1.2)
    ui.p.evaluate("waraq.panel('bookmarks')")
    ui.p.get_by_text("Third").click()
    ui.wait("waraq.pane.cur === 2")
    ui.p.evaluate("waraq.panel('search')")
    ui.p.fill("#leftBody input[type=search]", "cell 2")
    ui.p.wait_for_selector("text=3 found")
    ui.p.wait_for_selector(".hit.cur", state="attached")
    assert ui.p.evaluate("waraq.pane.cur") == 1
    ui.run("dark")
    assert ui.p.evaluate("document.documentElement.dataset.theme") == "dark"


def test_select_copy_and_highlight(ui, sample):
    ui.open(sample)
    ui.drag((74, 67), (185, 67))
    sel = ui.p.evaluate("getSelection().toString()")
    assert sel.startswith("Secret account")
    ui.run("highlight")
    ui.edits(1)
    a = ann(ui)[0]
    assert a["kind"] == "highlight" and a["rects"][0][0] == pytest.approx(72, abs=2) and a["rects"][0][2] == pytest.approx(185, abs=8)
    ui.run("strikeout")
    ui.drag((74, 109), (200, 109))
    ui.edits(2)
    assert ann(ui)[1]["kind"] == "strikeout"


def test_draw_move_restyle_erase_undo(ui, sample):
    ui.open(sample)
    n = 0
    for t in ("rect", "ellipse", "arrow", "line", "pen", "marker"):
        ui.run(t)
        ui.drag((400, 100), (500, 160))
        n += 1
        ui.edits(n)
        assert ann(ui)[-1]["kind"] == {"pen": "ink", "marker": "ink"}.get(t, t)
    ui.run("select")
    ui.run("undo")
    ui.edits(5)
    assert len(ann(ui)) == 5
    ui.wait("waraq.pane.pages.get(0).annots?.length === 5")
    ui.click(450, 130)
    ui.wait("waraq.pane.sel")
    ui.drag((450, 130), (450, 230))
    ui.edits(6)
    assert ann(ui)[-1]["rect"][1] == pytest.approx(200, abs=6)
    ui.wait("waraq.pane.sel && waraq.pane.sel.a.rect[1] > 190")
    ui.p.keyboard.press("Delete")
    ui.edits(7)
    assert len(ann(ui)) == 4
    ui.run("eraser")
    ui.drag((395, 130), (505, 130), steps=30)
    ui.edits(8)
    assert len(ann(ui)) == 0


def test_edit_text_in_place(ui, sample):
    ui.open(sample)
    ui.run("text")
    ui.p.wait_for_selector(".blk")
    ui.click(150, 67)
    ui.p.wait_for_selector(".ed textarea")
    assert ui.p.input_value(".ed textarea") == "Secret account number 12345 belongs to Sara"
    ui.p.fill(".ed textarea", "Edited heading")
    ui.p.get_by_title("Bold").click()
    ui.p.keyboard.press("Control+Enter")
    ui.edits(1)
    assert "Edited heading" in body(ui) and "Secret" not in body(ui)
    assert ui.d.renderer.style_at(0, next(r["rect"] for r in ui.d.renderer.lines(0) if "Edited" in r["text"]))["bold"]
    ui.click(400, 260)
    ui.p.wait_for_selector(".ed textarea")
    ui.p.keyboard.type("New words here")
    ui.p.keyboard.press("Control+Enter")
    ui.edits(2)
    r = next(r["rect"] for r in ui.d.renderer.lines(0) if "New words" in clean(r["text"]))
    assert r[0] == pytest.approx(400, abs=2) and r[1] == pytest.approx(253, abs=6)


def test_text_box_callout_note(ui, sample):
    ui.open(sample)
    ui.run("textbox")
    ui.drag((380, 100), (540, 140))
    ui.p.wait_for_selector(".ed textarea")
    ui.p.keyboard.type("Boxed")
    ui.p.keyboard.press("Control+Enter")
    ui.edits(1)
    ui.run("callout")
    ui.drag((300, 200), (400, 160))
    ui.p.keyboard.type("Look")
    ui.p.keyboard.press("Control+Enter")
    ui.edits(2)
    assert ann(ui)[0]["rect"][2] - ann(ui)[0]["rect"][0] == pytest.approx(160, abs=8)
    assert ann(ui)[1]["rect"][2] - ann(ui)[1]["rect"][0] == pytest.approx(150, abs=8)
    assert [a["kind"] for a in ann(ui)] == ["text", "text"] and ann(ui)[1]["callout"][0] == pytest.approx(300, abs=2)
    ui.run("note")
    ui.click(500, 60)
    ui.p.fill(".dlg textarea", "Remember")
    ui.press_main("Add")
    ui.edits(3)
    ui.p.evaluate("waraq.panel('comments')")
    ui.p.wait_for_selector("#leftBody >> text=Remember")


def test_picture_tools(ui, sample, photo, tmp_path):
    photo.save(tmp_path / "p.png")
    ui.open(sample)
    ui.run("image")
    ui.click(200, 350)
    ui.wait("waraq.pane.sel?.kind === 'image'")
    ui.drag((200, 350), (230, 380))
    ui.edits(1)
    from waraq.engine import content
    im = lambda: content.list_images(ui.d.pdf(), ui.d.pdf().pages[0])
    assert im()[0]["rect"][0] == pytest.approx(102, abs=1)
    ui.wait("waraq.pane.sel?.a.rect[0] > 100")
    ui.p.get_by_role("button", name="Rotate right").last.click()
    ui.edits(2)
    r = im()[0]["rect"]
    assert (r[2] - r[0], r[3] - r[1]) == pytest.approx((200, 300), abs=1)
    ui.shell.answers = [tmp_path / "p.png"]
    ui.run("insertImage")
    ui.edits(3)
    assert len(im()) == 2


def test_pages_and_save(ui, sample, tmp_path):
    orig = sample.read_bytes()
    ui.open(sample)
    ui.run("organize")
    ui.p.wait_for_selector(".grid-view .th")
    th = ui.p.locator(".grid-view .th")
    a, b = ui.p.locator("#leftBody .th").nth(0).bounding_box(), ui.p.locator("#leftBody .th").nth(1).bounding_box()
    assert a["y"] + a["height"] <= b["y"]                    # thumbnails must not overlap
    ui.p.wait_for_timeout(200)
    assert ui.p.evaluate("waraq.pane.zoom") > 0.5             # hidden view keeps its zoom
    th.nth(2).drag_to(th.nth(0), target_position=dict(x=5, y=60))
    ui.edits(1)
    assert "three" in body(ui, 0)
    ui.p.locator(".grid-view .th").nth(1).click()
    ui.run("rotateRight")
    ui.edits(2)
    assert ui.d.renderer.sizes[1] == (842, 595)
    ui.run("deletePages")
    ui.press_main("Delete")
    ui.edits(3)
    assert ui.d.renderer.count == 2
    ui.run("save")
    ui.shell.answers = [tmp_path / "copy.pdf"]
    ui.press_main("Save a copy…")
    ui.until(lambda: (tmp_path / "copy.pdf").exists(), "copy saved")
    ui.wait("!waraq.doc.st.dirty")
    assert sample.read_bytes() == orig
    d = Document(tmp_path / "copy.pdf")
    assert d.renderer.count == 2
    d.close()


def test_redact_through_ui(ui, sample):
    ui.open(sample)
    ui.p.evaluate("waraq.panel('search')")
    ui.p.fill("#leftBody input[type=search]", "12345")
    ui.p.wait_for_selector("text=1 found")
    ui.run("redact")
    ui.p.get_by_text("Mark all search matches").click()
    ui.p.wait_for_selector(".red", state="attached")
    ui.p.get_by_text("Apply redactions…").click()
    ui.press_main("Remove permanently")
    ui.until(lambda: len(ui.d.revs) == 1 and ui.d.dirty, "redaction")
    assert "12345" not in body(ui) and "belongs to Sara" in body(ui)


def test_dialogs_run_their_jobs(ui, sample, tmp_path):
    ui.open(sample)
    ui.run("watermark")
    ui.press_main("Add")
    ui.edits(1)
    ui.run("numbers")
    ui.press_main("Add")
    ui.edits(2)
    assert "2 / 3" in body(ui, 1)
    ui.run("splitDoc")
    ui.shell.answers = [tmp_path / "out"]
    ui.press_main("Choose folder…")
    ui.until(lambda: len(list((tmp_path / "out").glob("*.pdf"))) == 3, "split")
    ui.run("toWord")
    ui.shell.answers = [tmp_path / "o.docx"]
    ui.press_main("Export…")
    ui.until(lambda: (tmp_path / "o.docx").exists(), "docx")
    ui.run("properties")
    ui.p.get_by_label("Title").fill("New title")
    ui.press_main("Save changes")
    ui.edits(3)
    ui.run("protect")
    f = ui.p.locator(".dlg input[type=password]")
    f.nth(0).fill("open")
    f.nth(1).fill("own")
    f.nth(2).fill("own")
    ui.press_main("Protect")
    ui.edits(4)
    assert ui.d.encrypted
    ui.run("compress")
    ui.press_main("Reduce")
    ui.p.wait_for_selector(".toast >> text=/small as it can|is now/")
    ui.p.wait_for_timeout(100)
    ui.run("batch")
    b = tmp_path / "bt"
    ui.shell.answers = [[sample], b]
    ui.p.get_by_role("button", name="Add files…").click()
    ui.p.locator(".dlg select").first.select_option("metadata")
    ui.press_main("Choose folder…")
    ui.until(lambda: list(b.glob("*.pdf")), "batch")


def test_every_dialog_opens(ui, sample):
    ui.open(sample)
    for c in ["print", "properties", "compress", "merge", "insertFile", "replacePages", "extractPages", "splitDoc", "numbers",
              "watermark", "toWord", "toImages", "toText", "ocr", "protect", "batch", "sign", "nameField", "dateField",
              "settings", "shortcuts", "customize", "about", "flatten", "removeMeta", "history"]:
        ui.run(c)
        ui.p.wait_for_selector(".dlg", timeout=3000)
        ui.p.keyboard.press("Escape")
        ui.p.wait_for_selector(".dlg", state="detached", timeout=3000)
    for m in ["File", "Edit", "View", "Annotate", "Organize", "Convert", "Security", "Help"]:
        ui.p.get_by_role("menuitem", name=m, exact=True).click()
        assert ui.p.locator(".menu button").count() > 2
        ui.p.keyboard.press("Escape")


def test_every_command_in_menus_exists(ui):
    src = (document.paths.bundle_dir() / "waraq/ui/app.js").read_text("utf-8")
    block = src[src.index("const MENUS"):src.index("app.recentMenu")]
    ids = set(re.findall(r"'(\w+)'", re.sub(r"\{[^}]*\}", "", block)))
    known = set(ui.p.evaluate("Object.keys(waraq.cmd)"))
    assert ids - known <= {"recent", "favorites"}
    api = {m for m in dir(Api) if not m.startswith("_")}
    for f in ("app", "tools", "panels", "dialogs", "viewer"):
        used = set(re.findall(r"call\('(\w+)'", (document.paths.bundle_dir() / f"waraq/ui/{f}.js").read_text("utf-8")))
        assert used <= api, used - api


def test_signature(ui, sample):
    ui.open(sample)
    ui.run("sign")
    c = ui.p.locator("canvas.pad").bounding_box()
    ui.p.mouse.move(c["x"] + 40, c["y"] + 60)
    ui.p.mouse.down()
    ui.p.mouse.move(c["x"] + 160, c["y"] + 30, steps=6)
    ui.p.mouse.move(c["x"] + 280, c["y"] + 80, steps=6)
    ui.p.mouse.up()
    ui.press_main("Save drawing")
    ui.wait("waraq.tool === 'stamp'")
    ui.click(420, 330)
    ui.edits(1)
    assert ann(ui)[0]["kind"] == "stamp" and len(store.signatures()) >= 1


def test_compare_and_split_view(ui, sample, tmp_path):
    d = Document(sample)
    from waraq.engine import tools
    r = d.renderer.lines(0)[0]
    d.edit("t", lambda p: tools.replace_text(p, 0, [r["rect"]], "Changed line", dict(size=14), (72, 72, None)), [0])
    d.save(str(tmp_path / "v2.pdf"))
    d.close()
    ui.open(sample)
    ui.open(tmp_path / "v2.pdf")
    ui.run("compare")
    ui.p.locator(".dlg select").nth(0).select_option(index=0)
    ui.p.locator(".dlg select").nth(1).select_option(index=1)
    ui.press_main("Compare")
    ui.p.wait_for_selector("#right >> text=1 of 3 pages differ")
    ui.p.wait_for_selector(".dB", state="attached")
    assert ui.p.locator(".pane").count() == 2
    ui.p.get_by_text("Close comparison").click()
    assert ui.p.locator(".pane").count() == 1


def test_password_prompt_and_print(ui, sample, tmp_path):
    d = Document(sample)
    from waraq.engine import tools
    d.pending_encryption = ("own", tools.encryption("pw", "own", dict(copy=False, edit=False)))
    d.edit("p", lambda p: None, [])
    d.save(str(tmp_path / "locked.pdf"))
    d.close()
    ui.p.evaluate("p => { waraq.open(p) }", str(tmp_path / "locked.pdf"))
    ui.p.fill(".dlg input[type=password]", "wrong")
    ui.press_main("Open")
    ui.p.wait_for_selector("text=That password is not correct")
    ui.p.fill(".dlg input[type=password]", "pw")
    ui.press_main("Open")
    ui.p.wait_for_selector(".page img")
    assert ui.p.locator("[data-c=text]").is_disabled()
    ui.run("print")
    ui.p.evaluate("() => { window.printed = 0; const c = document.body.append.bind(document.body); document.body.append = f => { c(f); if (f.contentWindow) f.contentWindow.print = () => { window.printed = f.contentDocument.images.length } } }")
    ui.press_main("Continue")
    ui.wait("window.printed === 3")


def test_recovery_and_session(browser, sample):
    clean_slate()
    u = Ui(browser)
    u.open(sample)
    u.run("rotateRight")
    u.edits(1)
    u.p.wait_for_timeout(400)
    u.stop()                                          # closing with unsaved work keeps a copy
    v = Ui(browser)
    v.p.wait_for_selector("text=Recover unsaved work?")
    v.press_main("Recover")
    v.p.wait_for_selector(".page img")
    assert v.d.dirty and v.d.renderer.sizes[0] == (842, 595) and v.d.path == str(sample.resolve())
    v.d.save(overwrite=True)
    v.p.wait_for_timeout(400)
    v.stop()
    w = Ui(browser)
    w.p.wait_for_selector(".page img")                # session restored
    assert w.d.path == str(sample.resolve()) and not w.d.dirty
    assert u.errors == v.errors == w.errors == []
    w.stop()


def test_present_and_fullscreen(ui, sample):
    ui.open(sample)
    ui.run("present")
    ui.p.wait_for_selector("#show img")
    ui.p.keyboard.press("ArrowRight")
    ui.wait("document.querySelector('#show img').alt === 'Page 2'")
    ui.p.keyboard.press("Escape")
    ui.p.wait_for_selector("#show", state="detached")


def test_drop_file(ui, sample):
    import base64
    ui.p.evaluate("""b => { const f = new File([Uint8Array.from(atob(b), c => c.charCodeAt(0))], 'dropped.pdf'), t = new DataTransfer();
        t.items.add(f); document.dispatchEvent(new DragEvent('drop', { dataTransfer: t, bubbles: true, cancelable: true })); }""",
                  base64.b64encode(sample.read_bytes()).decode())
    ui.p.wait_for_selector(".page img")
    assert ui.d.path is None and ui.d.renderer.count == 3


def test_widened_paragraph_keeps_width_and_cycle_of_styles(ui, sample):
    ui.open(sample)
    ui.run("text")
    ui.p.wait_for_selector(".blk")
    ui.click(150, 109)
    ui.p.wait_for_selector(".ed textarea")
    ui.p.evaluate("() => { const t = document.querySelector('.ed textarea'); t.style.width = t.offsetWidth * 1.4 + 'px'; }")
    ui.p.keyboard.press("Control+Enter")
    ui.edits(1)
    lines = [r for r in ui.d.renderer.lines(0) if "Secret" not in r["text"]]
    assert len(lines) == 2 and lines[0]["rect"][2] > 380        # reflowed from three lines to two


def test_large_document_scrolls(ui, tmp_path):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "big.pdf"))
    for i in range(1500):
        c.drawString(72, 700, f"Marker {i}")
        c.showPage()
    c.save()
    ui.open(tmp_path / "big.pdf")
    t = time.time()
    ui.p.keyboard.press("End")
    ui.p.wait_for_selector(".page[data-i='1499'] img")
    assert time.time() - t < 3 and ui.p.locator(".page").count() < 12
    ui.p.evaluate("waraq.panel('search')")
    ui.p.fill("#leftBody input[type=search]", "marker 1234")
    ui.p.wait_for_selector("text=1 found", timeout=15000)
    ui.wait("waraq.pane.cur === 1234")
