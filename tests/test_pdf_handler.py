import os

import fitz
import pytest

from conftest import make_pdf, page_labels
from core.pdf_handler import PDFHandler


@pytest.fixture
def handler(pdfs, qapp):
    h = PDFHandler()
    assert h.open_document(pdfs[0])
    yield h
    h.close_document()


def test_open_missing_file_keeps_current_document(handler, tmp_path):
    rev = handler.revision
    assert not handler.open_document(str(tmp_path / "nope.pdf"))
    assert handler.doc is not None and handler.page_count == 3
    assert handler.revision == rev
    assert handler.last_error


def test_open_corrupt_file(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    h = PDFHandler()
    assert not h.open_document(str(bad))
    assert h.doc is None


def test_open_encrypted_requires_password(tmp_path):
    path = str(tmp_path / "enc.pdf")
    doc = fitz.open()
    doc.new_page()
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()
    assert PDFHandler.needs_password(path)
    h = PDFHandler()
    assert not h.open_document(path)
    assert "parola" in h.last_error.lower()
    assert h.open_document(path, password="secret")
    assert h.page_count == 1


@pytest.mark.parametrize("src,dst,expected", [
    (0, 1, ["A1", "A0", "A2"]),
    (0, 2, ["A1", "A2", "A0"]),
    (2, 0, ["A2", "A0", "A1"]),
    (1, 2, ["A0", "A2", "A1"]),
    (2, 1, ["A0", "A2", "A1"]),
])
def test_move_page_lands_on_target(handler, src, dst, expected):
    assert handler.move_page(src, dst)
    assert page_labels(handler.doc) == expected


def test_delete_page_and_last_page_protection(handler):
    assert handler.delete_page(1)
    assert page_labels(handler.doc) == ["A0", "A2"]
    assert handler.delete_page(0)
    assert not handler.delete_page(0)  # last page cannot be deleted
    assert handler.page_count == 1
    assert not handler.delete_page(5)


def test_merge_and_merge_corrupt(handler, pdfs, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"garbage")
    ok, errors = handler.merge_documents([pdfs[1], str(bad), str(tmp_path / "missing.pdf")])
    assert ok == 1 and len(errors) == 2
    assert page_labels(handler.doc) == ["A0", "A1", "A2", "B0", "B1"]
    assert handler.modified


def test_merge_same_file_into_itself(handler, pdfs):
    assert handler.merge_document(pdfs[0])
    assert handler.page_count == 6


def test_save_in_place_after_merge_and_delete(handler, pdfs):
    handler.merge_document(pdfs[1])
    handler.delete_page(0)
    assert handler.save_document()
    assert not handler.modified
    # document was re-opened and is still usable
    assert page_labels(handler.doc) == ["A1", "A2", "B0", "B1"]
    with fitz.open(pdfs[0]) as d:
        assert page_labels(d) == ["A1", "A2", "B0", "B1"]
    # no temp files left behind
    leftovers = [f for f in os.listdir(os.path.dirname(pdfs[0])) if f.startswith(".mantipdf-")]
    assert leftovers == []


def test_save_as_switches_to_new_file(handler, tmp_path):
    handler.rotate_page(0, 90)
    out = str(tmp_path / "out.pdf")
    assert handler.save_document(out)
    assert handler.filepath == os.path.abspath(out)
    with fitz.open(out) as d:
        assert d[0].rotation == 90


def test_render_is_safe_and_rotation_applied_once(handler):
    pix = handler.get_page_pixmap(0, scale=0.5)
    assert pix is not None and not pix.isNull()
    w, h = pix.width(), pix.height()
    assert h > w  # portrait
    handler.rotate_page(0, 90)
    pix = handler.get_page_pixmap(0, scale=0.5)
    assert pix.width() == h and pix.height() == w  # landscape after 90°
    handler.rotate_page(0, 90)
    pix = handler.get_page_pixmap(0, scale=0.5)
    assert (pix.width(), pix.height()) == (w, h)


def test_render_hidpi(handler, qapp):
    pix = handler.get_page_pixmap(0, scale=0.5, dpr=2.0)
    assert pix.devicePixelRatio() == 2.0
    logical = pix.deviceIndependentSize()
    plain = handler.get_page_pixmap(0, scale=0.5)
    assert abs(logical.width() - plain.width()) <= 1


def test_render_many_pages_stress(tmp_path, qapp):
    """Regression: QImage used freed memory -> random crashes when rendering
    many thumbnails (merge/delete rebuild all thumbnails)."""
    import gc
    path = make_pdf(tmp_path / "big.pdf", 60, "X")
    h = PDFHandler()
    assert h.open_document(path)
    images = []
    for _ in range(3):
        for i in range(h.page_count):
            images.append(h.get_page_pixmap(i, scale=0.3).toImage())
        gc.collect()
    # every image must still hold valid (white background) pixel data
    for img in images[::17]:
        assert img.pixelColor(2, 2).red() > 200


def test_split_all_and_ranges(handler, tmp_path):
    out = tmp_path / "split"
    out.mkdir()
    files = handler.split_pdf(str(out), True, None)
    assert len(files) == 3 and all(os.path.exists(f) for f in files)
    files = handler.split_pdf(str(out), False, [(0, 1), (2, 2), (5, 9)])
    assert len(files) == 2
    with fitz.open(files[0]) as d:
        assert d.page_count == 2


def test_open_image_is_converted_and_not_overwritten(tmp_path, qapp):
    from PyQt6.QtGui import QImage, QColor
    img_path = str(tmp_path / "pic.png")
    img = QImage(50, 40, QImage.Format.Format_RGB888)
    img.fill(QColor("red"))
    img.save(img_path)
    h = PDFHandler()
    assert h.open_document(img_path)
    assert h.page_count == 1
    assert h.filepath is None          # must use "Save As"
    assert not h.save_document()        # no path -> refuse instead of overwriting png


def test_operations_without_document_are_safe():
    h = PDFHandler()
    assert h.page_count == 0
    assert h.get_page_pixmap(0) is None
    assert not h.delete_page(0)
    assert not h.move_page(0, 1)
    assert not h.rotate_page(0, 90)
    assert not h.merge_document("x.pdf")
    assert h.split_pdf("/", True, None) == []
    assert not h.save_document()
