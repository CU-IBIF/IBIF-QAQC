# Builds dist/ibifqa: a folder that runs without Python (SHR-09).
#   pyinstaller --noconfirm packaging/ibifqa.spec
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas, binaries, hidden = [], [], []
# These load parts of themselves by name, or need files that lie next to their code.
for package in ("ibifqa", "streamlit", "rapidocr", "altair", "vl_convert", "onnxruntime"):
    found = collect_all(package)
    datas += found[0]
    binaries += found[1]
    hidden += found[2]
# The self-test names the versions of everything it relies on.
for package in ("pandas", "numpy", "openpyxl", "pillow", "reportlab", "PyYAML"):
    datas += copy_metadata(package)

analysis = Analysis(
    ["start.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=[*hidden, "openpyxl", "reportlab", "reportlab.pdfbase.ttfonts"],
    excludes=["tkinter", "matplotlib", "pytest", "mypy", "torch", "tensorflow", "IPython"],
)
program = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="ibifqa",
    console=True,  # its window shows that the hub is running, and closing it ends the hub
)
COLLECT(program, analysis.binaries, analysis.datas, name="ibifqa")
