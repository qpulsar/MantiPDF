"""Headless GUI regression tests for the crash scenarios (merge, delete,
save, move, stale annotation references)."""
import fitz
import pytest
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox, QListWidgetItem

from conftest import make_pdf, page_labels


@pytest.fixture
def window(qapp, monkeypatch, tmp_path):
    # Never touch the real keychain / network / modal dialogs in tests
    from core.security_manager import SecurityManager
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(lambda p: None))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.StandardButton.Ok)
    from PyQt6.QtCore import QSettings
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))

    from gui.main_window import MainWindow
    w = MainWindow(qapp)
    w.show()
    yield w
    w.pdf_handler.modified = False
    w.close()


def click(viewer, button=Qt.MouseButton.LeftButton, pos=None):
    label = viewer.image_label
    pos = pos or QPoint(label.width() // 2, label.height() // 2)
    QTest.mouseClick(label, button, Qt.KeyboardModifier.NoModifier, pos)


def select_first_annot(w):
    v = w.pdf_viewer
    v.set_annotation_mode("select")
    v.selected_annot = next(v.current_fitz_page.annots())
    v.image_label.repaint()


def add_rect_annot(w, page=0):
    p = w.pdf_handler.doc[page]
    a = p.add_rect_annot(fitz.Rect(100, 100, 300, 300))
    a.update()
    w.pdf_handler.modified = True
    w.display_page(page)


def test_delete_page_with_selected_annotation(window, pdfs):
    w = window
    assert w._open_file(pdfs[0])
    add_rect_annot(w, 0)
    select_first_annot(w)
    w.delete_page()                      # annotation's page disappears
    assert w.pdf_handler.page_count == 2
    assert w.pdf_viewer.selected_annot is None
    click(w.pdf_viewer)                  # used to crash on stale annot
    w.pdf_viewer.image_label.repaint()
    QTest.keyClick(w.pdf_viewer, Qt.Key.Key_Delete)


def test_save_with_selected_annotation(window, pdfs):
    w = window
    assert w._open_file(pdfs[0])
    add_rect_annot(w, 0)
    select_first_annot(w)
    assert w.save_pdf()                  # re-opens the document internally
    click(w.pdf_viewer)
    w.pdf_viewer.image_label.repaint()
    assert w.pdf_handler.doc is not None and not w.pdf_handler.modified


def test_click_square_annotation_in_select_mode(window, pdfs):
    """Square annotations have no vertices -> list(None) TypeError before."""
    w = window
    assert w._open_file(pdfs[0])
    add_rect_annot(w, 0)
    v = w.pdf_viewer
    v.set_annotation_mode("select")
    rect = v._pdf_rect_to_screen(fitz.Rect(100, 100, 300, 300))
    click(v, pos=rect.center().toPoint())
    assert v.selected_annot is not None
    QTest.mouseMove(v.image_label, rect.center().toPoint() + QPoint(20, 20))
    QTest.mouseRelease(v.image_label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       rect.center().toPoint() + QPoint(20, 20))


def test_merge_move_rotate_flow(window, pdfs, tmp_path):
    w = window
    assert w._open_file(pdfs[0])
    w._merge_files([pdfs[1], str(tmp_path / "missing.pdf")])
    assert w.pdf_handler.page_count == 5
    assert w.thumbnail_view.count() == 5
    w.display_page(0)
    w.move_selected_page("down")
    assert page_labels(w.pdf_handler.doc)[:2] == ["A1", "A0"]
    w.move_selected_page("bottom")
    assert page_labels(w.pdf_handler.doc)[-1] == "A0"
    assert w.current_page_index == 4
    w.thumbnail_view.page_moved.emit(4, 0)
    assert page_labels(w.pdf_handler.doc)[0] == "A0"
    w.rotate_right()
    w.rotate_180()
    w.zoom_in(); w.zoom_fit(); w.zoom_width()
    out = str(tmp_path / "merged.pdf")
    assert w.pdf_handler.save_document(out)
    with fitz.open(out) as d:
        assert d.page_count == 5 and d[0].rotation == 270


def test_delete_until_one_page_then_close(window, pdfs):
    w = window
    assert w._open_file(pdfs[0])
    for _ in range(5):
        w.delete_page()
    assert w.pdf_handler.page_count == 1
    w.close_pdf()
    assert w.pdf_handler.doc is None
    click(w.pdf_viewer)
    w.next_page(); w.delete_page(); w.rotate_left(); w.merge_pdf  # no crash without doc


def test_open_failure_keeps_previous_document(window, pdfs, tmp_path):
    w = window
    assert w._open_file(pdfs[0])
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"xx")
    assert not w._open_file(str(bad))
    assert w.pdf_handler.page_count == 3
    click(w.pdf_viewer)


def test_merge_folder_dialog_sort_does_not_crash(qapp, tmp_path):
    from gui.merge_folder_dialog import MergeFolderDialog
    for n in "cab":
        make_pdf(tmp_path / f"{n}.pdf", 1)
    (tmp_path / "._hidden.pdf").write_bytes(b"x")
    d = MergeFolderDialog()
    d.folder_path = str(tmp_path)
    d._load_pdfs()
    assert d.list_widget.count() == 3
    d._sort_by_name(reverse=True)
    d._sort_by_name()
    import gc; gc.collect()
    names = [d.list_widget.item(i).text() for i in range(d.list_widget.count())]
    assert names == ["a.pdf", "b.pdf", "c.pdf"]
    d.list_widget.item(2).setSelected(True)
    d._move_up(); d._move_up(); d._move_up()
    assert d.get_ordered_file_paths()[0].endswith("c.pdf")


def test_exception_in_viewer_event_is_contained(window, pdfs, monkeypatch):
    w = window
    assert w._open_file(pdfs[0])
    v = w.pdf_viewer
    v.set_annotation_mode("select")
    monkeypatch.setattr(v, "_screen_to_pdf", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    click(v)  # must not abort the process
