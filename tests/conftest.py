import os
import sys
import tempfile

os.environ["WARAQ_DATA"] = tempfile.mkdtemp(prefix="waraq-test-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from waraq.engine import fonts, jobs
from waraq.engine.document import Document

ARABIC = "مرحبا بالعالم، هذا نص عربي رقم 123 مع English داخل السطر."


@pytest.fixture
def job():
    return jobs.Quiet()


@pytest.fixture
def photo():
    im = Image.new("RGB", (600, 400))
    im.putdata([(x * 255 // 600, y * 255 // 400, (x * y) % 255) for y in range(400) for x in range(600)])
    return im


@pytest.fixture
def sample(tmp_path, photo):
    """Three pages: text, table and image, plus bookmarks, a link and form XObject."""
    p = tmp_path / "ملف تجريبي sample.pdf"
    c = canvas.Canvas(str(p), pagesize=(595, 842))
    c.setTitle("Sample")
    c.setAuthor("Sara")
    c.bookmarkPage("one")
    c.addOutlineEntry("First", "one", 0)
    c.setFont("Helvetica", 14)
    c.drawString(72, 770, "Secret account number 12345 belongs to Sara")
    c.setFont("Times-Roman", 11)
    for i, l in enumerate(["This is the first line of a paragraph that goes on for a while",
                           "and continues onto a second line with similar width as before,", "then ends here."]):
        c.drawString(72, 730 - i * 14, l)
    c.drawImage(ImageReader(photo), 72, 400, 300, 200)
    c.linkRect("", "three", (72, 300, 172, 320))
    c.showPage()
    c.bookmarkPage("two")
    c.addOutlineEntry("Second", "two", 0)
    c.setFont("Helvetica", 11)
    for r in range(4):
        for k in range(3):
            c.rect(72 + k * 120, 700 - r * 24, 120, 24)
            c.drawString(78 + k * 120, 707 - r * 24, f"cell {r}{k}")
    c.showPage()
    c.bookmarkPage("three")
    c.addOutlineEntry("Third", "three", 0)
    c.beginForm("logo")
    c.setFont("Helvetica", 12)
    c.drawString(0, 0, "Inside form CONFIDENTIAL")
    c.endForm()
    c.saveState()
    c.translate(100, 500)
    c.doForm("logo")
    c.restoreState()
    c.drawString(72, 700, "Page three last")
    c.showPage()
    c.save()
    return p


@pytest.fixture
def doc(sample):
    d = Document(sample)
    yield d
    d.close()


def scan_image(lines, size=(1654, 2339), px=46):
    im = Image.new("L", size, 250)
    d = ImageDraw.Draw(im)
    fam = next(f for f in ("Arial", "Liberation Sans") if f in fonts.catalog())
    y = 200
    for text, rtl in lines:
        path = fonts.catalog()["DejaVu Sans" if rtl and "DejaVu Sans" in fonts.catalog() else fam][(False, False)][0]
        f = ImageFont.truetype(path, px)
        if rtl:
            d.text((size[0] - 150, y), text, font=f, fill=20, anchor="ra", direction="rtl", language="ar")
        else:
            d.text((150, y), text, font=f, fill=20)
        y += px * 2
    return im
