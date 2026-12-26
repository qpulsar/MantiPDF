"""Document search and table of contents."""
import fitz
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from core import pdf_search


@pytest.fixture
def w(window, tmp_path):
    d = fitz.open()
    texts = ["İSTANBUL ve Iğdır, ıslak ŞEKER istanbul", "boş sayfa",
             "Şeker fabrikası çok uzun bir satır sonunda bölünen cümle " * 3]
    for t in texts:
        d.new_page().insert_htmlbox((50, 50, 300, 700), t)
    d.set_toc([[1, "Giriş", 1], [2, "Alt başlık", 2], [1, "Sonuç", 3]])
    path = str(tmp_path / "s.pdf")
    d.save(path)
    d.close()
    assert window._open_file(path)
    return window


def search(w, text):
    w.act["find"].trigger()
    w.find_bar.input.setText(text)
    for _ in range(100):
        QTest.qWait(10)
        if not w.find_bar._typing.isActive() and not w.find_bar._queue:
            return w.find_bar
    raise AssertionError("search did not finish")


@pytest.mark.parametrize("query,count", [("istanbul", 2), ("IĞDIR", 1), ("şeker", 1), ("ISLAK  şeker", 1), ("yok", 0), (" ", 0)])
def test_turkish_case_insensitive(w, query, count):
    assert len(pdf_search.find_on_page(w.pdf_handler.doc[0], query)) == count


def test_match_across_lines_has_a_rectangle_per_line(w):
    hits = pdf_search.find_on_page(w.pdf_handler.doc[2], "şeker fabrikası çok uzun bir satır sonunda bölünen cümle")
    assert len(hits) == 3 and all(len(h) >= 2 for h in hits)


@pytest.mark.parametrize("rotation", [0, 90])
def test_hit_is_where_the_word_is(w, rotation):
    page = w.pdf_handler.doc[0]
    page.set_rotation(rotation)
    word = fitz.Rect(page.get_text("words")[0][:4])
    hit = pdf_search.find_on_page(page, "istanbul")[0][0]
    assert abs(hit.x0 - word.x0) < 1 and abs(hit.x1 - word.x1) < 1 and hit.intersects(word)


def test_steps_through_pages_and_wraps(w):
    bar = search(w, "şeker")
    assert w.current_page_index == 0 and bar.count.text() == "1 / 4"
    QTest.keyClick(bar.input, Qt.Key.Key_Return)
    assert w.current_page_index == 2 and bar.count.text() == "2 / 4"
    assert w.pdf_viewer.search_current == 0 and len(w.pdf_viewer.search_hits) == 3
    w.pdf_viewer.canvas.repaint()
    QTest.keyClick(bar.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    w.act["find_prev"].trigger()
    assert bar.count.text() == "4 / 4"
    w._escape()
    assert bar.isHidden() and w.pdf_viewer.search_hits == []


def test_results_follow_page_changes(w):
    bar = search(w, "şeker")
    w.delete_page()
    QTest.qWait(100)
    assert sorted(bar.hits) == [1] and bar.count.text() == "3 sonuç"
    w.close_pdf()
    assert bar.isHidden()


def test_no_result(w):
    bar = search(w, "bulunmayan")
    assert bar.count.text() == "Sonuç yok" and not bar.buttons[0].isEnabled()


def test_outline(w):
    tree = w.outline_view.tree
    assert tree.topLevelItemCount() == 2 and tree.topLevelItem(0).childCount() == 1
    w.outline_view._open(tree.topLevelItem(1))
    assert w.current_page_index == 2 and tree.currentItem().text(0) == "Sonuç"
    w.display_page(1)
    assert tree.currentItem().text(0) == "Alt başlık"
    w.delete_page()                                   # target of "Alt başlık"
    child = w.outline_view.tree.topLevelItem(0).child(0)
    assert child.isDisabled()
    w.outline_view._open(child)
    w.undo()
    assert not w.outline_view.tree.topLevelItem(0).child(0).isDisabled()


def test_document_without_outline(window, pdfs):
    assert window._open_file(pdfs[0])
    assert window.outline_view.layers.currentWidget() is window.outline_view.empty
