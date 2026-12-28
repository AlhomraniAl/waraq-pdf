"""Checks a finished build: `"Waraq PDF.exe" --self-test result.json`. Exercises the engine without a window."""
import json
import os
import tempfile
import traceback
from pathlib import Path


def run(out):
    results = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["WARAQ_DATA"] = tmp
        tmp = Path(tmp)
        from .engine import annots, content, convert, document, fonts, jobs, ocr, pages, tools
        job = jobs.Quiet()
        state = {}

        def check(name):
            def deco(fn):
                try:
                    results[name] = fn() or "ok"
                except Exception:
                    results[name] = "FAILED " + traceback.format_exc()[-900:]
            return deco

        @check("create and open")
        def _():
            import pikepdf
            p = pikepdf.new()
            pages.blank(p, 0, 2, (595, 842))
            content.write_text(p, p.pages[0], "Secret 12345 sample words\nمرحبا بالعالم", dict(size=20), 60, 60)
            p.save(tmp / "a.pdf")
            state["d"] = document.Document(tmp / "a.pdf")
            assert "Secret 12345" in state["d"].renderer.text(0)

        @check("fonts")
        def _():
            n = len(fonts.families())
            assert n > 3
            return f"ok, {n} families"

        @check("render")
        def _():
            assert state["d"].renderer.image(0, 2).width == 1190

        @check("annotate and flatten")
        def _():
            d = state["d"]
            d.edit("a", lambda p: annots.add(p, p.pages[0], dict(kind="text", rect=[60, 300, 300, 340], text="Box")), [0])
            d.edit("f", lambda p: annots.flatten(p, p.pages[0]), [0])
            assert "Box" in d.renderer.text(0)

        @check("redact")
        def _():
            d = state["d"]
            r = d.renderer.search(0, "12345")[0]["rects"]
            d.edit("r", lambda p: tools.redact(p, {0: r}, job), [0])
            assert "12345" not in d.renderer.text(0) and "sample" in d.renderer.text(0)

        @check("standard font metrics")
        def _():
            import pikepdf
            assert content.FontMetrics(pikepdf.Dictionary(Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)).widths[65] > 600

        @check("PDF to Word")
        def _():
            d = state["d"]
            convert.to_docx(d.pdf(), d.renderer, [0], tmp / "a.docx", job)

        @check("Word to PDF")
        def _():
            return "ok, by " + convert.office_to_pdf(tmp / "a.docx", tmp / "b.pdf", job)["engine"]

        @check("OCR")
        def _():
            d = state["d"]
            im = d.renderer.image(0, 300 / 72)
            words = " ".join(w[0] for w in ocr.recognise(im, ["eng"], job))
            assert "sample" in words, words
            assert {"ara", "eng"} <= set(ocr.tessdata())

        @check("encrypt")
        def _():
            d = state["d"]
            d.pending_encryption = ("o", tools.encryption("u", "o", {}))
            d.edit("e", lambda p: None, [])
            d.save(str(tmp / "c.pdf"))
            document.Document(tmp / "c.pdf", "u").close()
        if state.get("d"):
            state["d"].close()
    Path(out).write_text(json.dumps(results, indent=1, ensure_ascii=False), "utf-8")
    return 1 if any(v.startswith("FAILED") for v in results.values()) else 0
