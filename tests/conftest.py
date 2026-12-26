import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import fitz  # noqa: E402


def make_pdf(path, pages=3, label="P", size=(595, 842)):
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=size[0], height=size[1])
        page.insert_text((72, 72), f"{label}{i}", fontsize=24)
    doc.save(path)
    doc.close()
    return str(path)


def page_labels(doc):
    return [doc[i].get_text().strip() for i in range(doc.page_count)]


@pytest.fixture
def pdfs(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3, "A")
    b = make_pdf(tmp_path / "b.pdf", 2, "B")
    return a, b


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QMessageBox
    # Never touch the real keychain / network / modal dialogs in tests
    from core.security_manager import SecurityManager
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(lambda p: None))
    from core.ai_handler import AIHandler
    monkeypatch.setattr(AIHandler, "generate_response_async", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.StandardButton.Ok)
    from PyQt6.QtCore import QSettings
    import gui.main_window as mw
    ini = str(tmp_path / "settings.ini")        # never the user's own settings
    monkeypatch.setattr(mw, "QSettings", lambda *a: QSettings(ini, QSettings.Format.IniFormat))
    monkeypatch.setattr(mw.MainWindow, "_index_for_ai", lambda self: None)
    w = mw.MainWindow(qapp)
    w.show()
    yield w
    w.pdf_handler.modified = False
    w.close()
