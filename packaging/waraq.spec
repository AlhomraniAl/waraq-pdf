# PyInstaller recipe. Run through build.ps1, which prepares packaging/tesseract first.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

root = Path(SPECPATH).parent
datas = [(str(root / "waraq/ui"), "waraq/ui"), (str(root / "tessdata"), "tessdata"), (str(root / "THIRD_PARTY.md"), ".")]
tess = root / "packaging/tesseract"
if tess.is_dir():
    datas.append((str(tess), "tesseract"))
for pkg in ("docx", "pdfminer", "mammoth", "pypdfium2", "pypdfium2_raw", "reportlab"):
    datas += collect_data_files(pkg)
a = Analysis([str(root / "main.py")], pathex=[str(root)], datas=datas,
             binaries=collect_dynamic_libs("pypdfium2_raw"),
             hiddenimports=collect_submodules("reportlab.pdfbase") + ["waraq.selftest", "clr"],
             excludes=["tkinter", "pytest", "playwright", "matplotlib", "scipy", "PyQt5", "PySide6"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Waraq PDF", console=False, icon=str(root / "packaging/icon.ico"))
COLLECT(exe, a.binaries, a.datas, name="Waraq PDF")
