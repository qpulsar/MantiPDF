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
