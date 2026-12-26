"""Drawing/editing engine: what is stored must be exactly what the user drew."""
import fitz
import pytest

from conftest import make_pdf
from core import pdf_annotations as pa
from core.pdf_handler import PDFHandler

RED, BLUE = (1, 0, 0), (0, 0, 1)
SPECS = {
    "rect": {"kind": "rect", "rect": [100, 200, 220, 260], "stroke": RED, "fill": (1, 1, 0), "width": 5, "opacity": .5},
    "ellipse": {"kind": "ellipse", "rect": [100, 200, 220, 260], "stroke": RED, "fill": None, "width": 1, "opacity": 1},
    "line": {"kind": "line", "rect": [0, 0, 1, 1], "points": [(100, 300), (50, 200)], "stroke": BLUE, "width": 3,
             "opacity": 1, "arrow": "end"},
    "ink": {"kind": "ink", "rect": [0, 0, 1, 1], "strokes": [[(10, 10), (40, 60), (80, 20)]], "stroke": BLUE,
            "width": 2, "opacity": 1},
    "text": {"kind": "text", "rect": [100, 200, 300, 240], "text": "ğüşıöç ĞÜŞİÖÇ\n<b> & \"x\"", "font": "serif",
             "size": 14, "bold": True, "align": 1, "stroke": RED, "fill": (1, 1, .8), "opacity": 1},
    "stamp": {"kind": "stamp", "rect": [100, 200, 260, 240], "text": "ONAYLANDI", "font": "sans", "size": 20,
              "bold": True, "align": 1, "stroke": (0, .5, 0), "width": 2, "opacity": 1},
    "note": {"kind": "note", "rect": [100, 200, 118, 218], "text": "çok\nönemli", "stroke": (1, .8, 0), "opacity": 1},
}


@pytest.fixture
def h(tmp_path, qapp):
    handler = PDFHandler()
    assert handler.open_document(make_pdf(tmp_path / "a.pdf", 2))
    yield handler
    handler.close_document()


def approx(a, b, tol=0.6):
    assert len(a) == len(b)
    assert all(abs(x - y) <= tol for x, y in zip(a, b)), (list(a), list(b))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("name", SPECS)
def test_roundtrip_and_repeated_moves_do_not_drift(h, name, rotation):
    if rotation:
        h.rotate_page(0, rotation)
    spec = SPECS[name]
    xref = h.annotations.create(0, spec)
    got = h.list_annotations(0)[0]
    assert got["kind"] == spec["kind"]
    approx(pa.bounds(got), pa.bounds(spec))
    first = pa.bounds(got)
    for _ in range(5):
        xref = h.annotations.update(0, xref, pa.translated(h.list_annotations(0)[0], 10, 4))
    got = h.list_annotations(0)
    assert len(got) == 1
    approx(pa.bounds(got[0]), [first.x0 + 50, first.y0 + 20, first.x1 + 50, first.y1 + 20], 1.5)
    for key in ("text", "size", "font", "bold", "align", "arrow", "width"):
        if key in spec:
            assert got[0][key] == spec[key], key
    approx(got[0]["stroke"], spec["stroke"], .01)
    assert abs(got[0]["opacity"] - spec["opacity"]) < .01


def test_turkish_text_is_really_on_the_page_after_saving(h):
    h.edit("Metin", h.annotations.create, 0, SPECS["text"])
    assert h.save_document()
    page = h.doc[0]
    text = next(page.annots()).get_text()
    assert "ğüşıöç ĞÜŞİÖÇ" in text and '<b> & "x"' in text


def test_text_box_grows_to_fit(h):
    spec = dict(SPECS["text"], text="uzun metin " * 40, rect=[100, 100, 200, 110])
    fitted = h.annotations.fit_text(0, spec)
    assert fitted["rect"][3] - fitted["rect"][1] > 200


def test_changing_an_object_keeps_its_layer(h):
    a = h.annotations
    xs = [a.create(0, pa.translated(SPECS["rect"], i * 5, 0)) for i in range(3)]
    s = h.list_annotations(0)[0]
    s["stroke"] = BLUE
    new = a.update(0, xs[0], s)
    assert [x["xref"] for x in h.list_annotations(0)] == [new, xs[1], xs[2]]
    a.restack(0, new, True)
    assert [x["xref"] for x in h.list_annotations(0)] == [xs[1], xs[2], new]


def test_undo_redo_annotations_and_pages(h):
    h.edit("Ekle", h.annotations.create, 0, SPECS["rect"], page=0)
    xref = h.list_annotations(0)[0]["xref"]
    h.edit("Sil", h.annotations.delete, 0, xref, page=0)
    h.delete_page(1)
    assert h.page_count == 1
    assert h.undo()["label"] == "Sayfa silme" and h.page_count == 2
    h.undo()
    assert h.list_annotations(0)[0]["xref"] == xref
    h.undo()
    assert h.list_annotations(0) == [] and not h.modified and h.undo() is None
    h.redo(); h.redo(); h.redo()
    assert h.page_count == 1 and h.redo() is None and h.modified


def test_failed_edit_changes_nothing(h):
    h.edit("Ekle", h.annotations.create, 0, SPECS["rect"])
    assert h.edit("Bozuk", h.annotations.create, 0, {"kind": "nope", "rect": [0, 0, 1, 1]}) is None
    assert h.last_error and len(h.list_annotations(0)) == 1 and h.undo_label == "Ekle"


def test_saving_keeps_password_protection(tmp_path, qapp):
    path = str(tmp_path / "enc.pdf")
    d = fitz.open(); d.new_page()
    d.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="gizli", owner_pw="o"); d.close()
    h = PDFHandler()
    assert h.open_document(path, "gizli")
    h.edit("Ekle", h.annotations.create, 0, SPECS["rect"])
    h.undo(); h.redo()
    assert h.save_document() and h.page_count == 1
    assert len(h.list_annotations(0)) == 1
    assert PDFHandler.needs_password(path)


def test_foreign_annotations_keep_appearance_when_moved(h):
    a = h.doc[0].add_stamp_annot(fitz.Rect(50, 50, 250, 100), stamp=0)
    spec = h.list_annotations(0)[0]
    assert spec["kind"] == "other"
    before = fitz.Rect(spec["rect"])
    h.annotations.update(0, a.xref, pa.translated(spec, 30, 40))
    approx(h.list_annotations(0)[0]["rect"], [before.x0 + 30, before.y0 + 40, before.x1 + 30, before.y1 + 40])


@pytest.mark.parametrize("width", [1, 4, 12])
def test_shape_is_rendered_where_it_was_drawn(h, width):
    h.annotations.create(0, dict(SPECS["rect"], fill=None, opacity=1, width=width))
    pix = h.doc[0].get_pixmap()
    red = [(x, y) for y in range(180, 280) for x in range(80, 240)
           if pix.pixel(x, y)[0] > 200 and pix.pixel(x, y)[1] < 100]
    xs, ys = [p[0] for p in red], [p[1] for p in red]
    d = width / 2
    approx([min(xs), min(ys), max(xs) + 1, max(ys) + 1], [100 - d, 200 - d, 220 + d, 260 + d], 1.1)
