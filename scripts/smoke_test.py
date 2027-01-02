"""Starts the PyInstaller build with a PDF and checks that it stays alive.

Catches packaging mistakes (missing modules, libraries or resources) that the
unit tests, which run from source, cannot see.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz

SECONDS = 25
ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()

if sys.platform == "win32":
    exe = ROOT / "dist/MantiPDF/MantiPDF.exe"
    data = Path(os.environ["LOCALAPPDATA"])
elif sys.platform == "darwin":
    exe = ROOT / "dist/MantiPDF.app/Contents/MacOS/MantiPDF"
    data = HOME / "Library/Application Support"
else:
    exe = ROOT / "dist/MantiPDF/MantiPDF"
    data = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
log = data / "MantiPDF/MantiPDF/logs/mantipdf.log"
offset = log.stat().st_size if log.exists() else 0

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    pdf = Path(tmp) / "smoke.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "MantiPDF")
        doc.save(pdf)
    proc = subprocess.Popen([str(exe), str(pdf)], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        code = proc.wait(SECONDS)
        sys.exit(f"Application exited early with code {code}")
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()

if not log.exists():
    sys.exit(f"Application did not write its log: {log}")
text = log.read_bytes()[offset:].decode("utf-8", "replace")
print(text)
# Keyring errors are expected on headless machines and are not checked
if "Unhandled exception" in text or "No module named" in text:
    sys.exit("The packaged application is broken, see the log above")
print("Smoke test passed")
