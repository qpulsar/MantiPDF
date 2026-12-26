"""Every drawing/editing tool, driven with real mouse and keyboard events."""
import fitz
import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest

from core import pdf_annotations as pa

L, NO, SHIFT = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def v(window, tmp_path):
    path = str(tmp_path / "text.pdf")
    d = fitz.open()
    for i in range(2):
        p = d.new_page()
        for n in range(20):
            p.insert_text((72, 100 + n * 18), "Birinci ikinci besinci altinci yedinci")
    d.save(path)
    d.close()
    window.resize(1200, 900)
    assert window._open_file(path)
    QTest.qWait(60)
    window.pdf_viewer.window_ref = window
    return window.pdf_viewer


def drag(v, a, b, mod=NO, steps=6):
    a, b = v.to_screen(*a).toPoint(), v.to_screen(*b).toPoint()
    QTest.mousePress(v.canvas, L, mod, a)
    for i in range(1, steps + 1):
        pos = QPointF(a + (b - a) * i / steps)
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtWidgets import QApplication
        QApplication.sendEvent(v.canvas, QMouseEvent(QEvent.Type.MouseMove, pos, v.canvas.mapToGlobal(pos),
                                                     Qt.MouseButton.NoButton, L, mod))
    v.canvas.repaint()
    QTest.mouseRelease(v.canvas, L, mod, b)
    v.canvas.repaint()


def click(v, x, y, double=False):
    p = v.to_screen(x, y).toPoint()
    QTest.mouseClick(v.canvas, L, NO, p)
    if double:
        QTest.mouseDClick(v.canvas, L, NO, p)


def tool(v, name):
    v.window_ref.act[f"tool_{name}"].trigger()


def near(a, b, tol=1.5):
    assert all(abs(x - y) <= tol for x, y in zip(a, b)), (list(a), list(b))


def only(v):
    assert len(v.specs) == 1, v.specs
    return v.specs[0]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("name", ["rect", "ellipse", "line", "arrow"])
def test_shape_lands_where_drawn_then_moves_and_resizes(v, name, rotation):
    v.pdf_handler.rotate_page(0, rotation) if rotation else None
    v.window_ref.display_page(0)
    tool(v, name)
    drag(v, (100, 500), (220, 560))
    s = only(v)
    near(pa.bounds(s), (100, 500, 220, 560))
    assert v.tool == "select" and v.selected == s["xref"]
    if name == "arrow":
        assert s["arrow"] == "end"
    start = (100, 515) if name in ("rect", "ellipse") else (160, 530)
    drag(v, start, (start[0] + 50, start[1] + 40))
    s = only(v)
    near(pa.bounds(s), (150, 540, 270, 600), 2.5)
    if name == "arrow":
        assert s["arrow"] == "end"                 # used to be lost on moving
    drag(v, (270, 600), (320, 660))                # corner handle / line end
    near(pa.bounds(only(v)), (150, 540, 320, 660), 3)
    assert only(v)["width"] == 2
    for _ in range(3):
        v.window_ref.act["undo"].trigger()
    assert v.specs == []


def test_highlight_follows_the_text(v):
    tool(v, "highlight")
    drag(v, (75, 97), (150, 115))                   # from line 1 to line 2
    s = only(v)
    assert s["kind"] == "highlight" and len(s["quads"]) == 8     # two lines
    assert v.tool == "highlight"                     # stays active
    tool(v, "strikeout")
    drag(v, (75, 151), (150, 151))
    assert [x["kind"] for x in v.specs] == ["highlight", "strikeout"]


def test_ink_and_stamp(v):
    tool(v, "ink")
    drag(v, (100, 500), (200, 550))
    drag(v, (100, 600), (200, 650))
    assert [s["kind"] for s in v.specs] == ["ink", "ink"]
    tool(v, "stamp")
    v.window_ref.style_bar.stamp.setCurrentText("GİZLİ")
    click(v, 300, 600)
    s = v.specs[-1]
    assert s["kind"] == "stamp" and s["text"] == "GİZLİ"
    near([(s["rect"][0] + s["rect"][2]) / 2, (s["rect"][1] + s["rect"][3]) / 2], [300, 600])


def test_text_box_typing_editing_and_escape(v):
    tool(v, "text")
    click(v, 100, 600)
    v.editor.insertPlainText("Türkçe ğüşıöç İ\nikinci satır")
    click(v, 400, 750)                               # outside: done
    s = only(v)
    assert s["text"] == "Türkçe ğüşıöç İ\nikinci satır" and v.editor is None
    click(v, 110, 603, double=True)
    assert v.editor is not None
    v.editor.setPlainText("değişti")
    v.cancel()                                       # Esc
    assert only(v)["text"].startswith("Türkçe")
    click(v, 110, 603, double=True)
    v.editor.setPlainText("değişti ğ")
    assert v.window_ref.save_pdf()                   # saving takes the text along
    with fitz.open(v.pdf_handler.filepath) as d:
        assert "değişti ğ" in next(d[0].annots()).get_text()


def test_empty_text_creates_nothing(v):
    for name in ("text", "note"):
        tool(v, name)
        click(v, 100, 600)
        v.editor.setPlainText("   ")
        click(v, 400, 750)
    assert v.specs == [] and not v.pdf_handler.modified


def test_note(v):
    tool(v, "note")
    click(v, 300, 600)
    v.editor.setPlainText("uzun\nnot")
    v.flush()
    s = only(v)
    assert s["kind"] == "note" and s["text"] == "uzun\nnot"
    drag(v, (308, 608), (358, 658))
    near(only(v)["rect"][:2], (350, 650))
    assert only(v)["text"] == "uzun\nnot"


def test_style_changes_only_touch_the_changed_property(v):
    """The stamp colour used to leak into a selected circle."""
    tool(v, "ellipse")
    drag(v, (100, 500), (220, 560))
    before = only(v)
    tool(v, "stamp")
    click(v, 300, 600)
    v.select(before["xref"])
    bar = v.window_ref.style_bar
    assert bar.width_box.value() == 2
    bar.width_box.setValue(6)
    bar.width_box.setValue(7)
    v.flush()
    s = v.specs[0]
    assert s["width"] == 7
    near(s["stroke"], before["stroke"], .01)
    near(s["rect"], before["rect"], .5)
    v.window_ref.undo()                              # both steps are one change
    assert v.specs[0]["width"] == 2
    near(v.styles["stamp"]["stroke"], (.07, .5, .2), .01)


def test_text_style_survives_resize(v):
    v.styles["text"].update(size=20, font="serif", bold=True, stroke=(1, 0, 0))
    tool(v, "text")
    drag(v, (100, 500), (300, 540))
    v.editor.setPlainText("Merhaba dünya nasılsın")
    v.flush()
    r = only(v)["rect"]
    v.select(only(v)["xref"])
    drag(v, (r[2], (r[1] + r[3]) / 2), (200, (r[1] + r[3]) / 2))
    s = only(v)
    assert (s["size"], s["font"], s["bold"], s["stroke"]) == (20, "serif", True, (1, 0, 0))
    assert s["rect"][3] - s["rect"][1] > 60          # wrapped: the box has grown


def test_shift_draws_square_and_straight_lines(v):
    tool(v, "rect")
    drag(v, (100, 500), (200, 530), SHIFT)
    b = pa.bounds(only(v))
    assert abs(b.width - b.height) < 1
    tool(v, "line")
    drag(v, (300, 600), (400, 606), SHIFT)
    assert pa.bounds(v.specs[-1]).height < 1


def test_select_text_copy_and_mark(v, qapp):
    drag(v, (75, 97), (118, 97))
    assert v.selected_text() == "Birinci ikinci"
    v.copy()
    assert qapp.clipboard().text() == "Birinci ikinci"
    v.window_ref.style_bar.text_action.emit("underline")
    assert only(v)["kind"] == "underline"


def test_keyboard_delete_nudge_duplicate_and_layers(v):
    tool(v, "rect")
    drag(v, (100, 500), (200, 550))
    for _ in range(3):
        QTest.keyClick(v, Qt.Key.Key_Right)
    v.flush()
    near(only(v)["rect"], (103, 500, 203, 550))
    v.window_ref.act["duplicate"].trigger()
    assert len(v.specs) == 2 and v.selected == v.specs[1]["xref"]
    v.window_ref.act["back"].trigger()
    assert v.selected == v.specs[0]["xref"]
    v.window_ref.act["delete"].trigger()
    assert len(v.specs) == 1
    v.window_ref.act["undo"].trigger()
    assert len(v.specs) == 2


def test_escape_during_a_drag_restores_everything(v):
    tool(v, "rect")
    drag(v, (100, 500), (200, 550))
    before = [dict(s) for s in v.specs]
    a, b = v.to_screen(100, 520).toPoint(), v.to_screen(200, 700).toPoint()
    QTest.mousePress(v.canvas, L, NO, a)
    v.on_move(_Move(b))
    assert v._preview
    v.cancel()
    QTest.mouseRelease(v.canvas, L, NO, b)
    assert v.specs == before and v._preview is None
    v.reload()
    assert v.specs == before                         # not left hidden either


class _Move:
    def __init__(self, p):
        self.p = QPointF(p)

    def position(self):
        return self.p

    def modifiers(self):
        return NO


def test_drag_is_one_undo_step_and_renders_the_page_once(v, monkeypatch):
    tool(v, "rect")
    drag(v, (100, 500), (200, 550))
    calls, real = [], v.render
    monkeypatch.setattr(v, "render", lambda: (calls.append(1), real()))
    undo = len(v.pdf_handler._undo)
    drag(v, (100, 520), (200, 620), steps=40)
    assert len(calls) == 2 and len(v.pdf_handler._undo) == undo + 1


def test_high_zoom_uses_a_tile_and_keeps_coordinates(v):
    tool(v, "rect")
    drag(v, (100, 200), (200, 250))
    v.set_scale(10)
    v._render_tile()
    assert v._base.width() * v._base.height() < 13_000_000 and v._tile
    p = v.to_pdf(v.to_screen(123, 234))
    near(p, (123, 234), .01)
    v.canvas.repaint()


def test_page_turn_while_typing_keeps_the_text(v):
    tool(v, "text")
    click(v, 100, 600)
    v.editor.setPlainText("yarım")
    v.window_ref.act["next"].trigger()
    assert v.window_ref.current_page_index == 1
    assert v.pdf_handler.list_annotations(0)[0]["text"] == "yarım"


def test_thumbnail_drop_target(v):
    t = v.window_ref.thumbnail_view
    r = t.visualItemRect(t.item(1))
    assert t.drop_target(0, r.center() + QPoint(0, 20)) == 1
    assert t.drop_target(0, r.center() - QPoint(0, 20)) == 0
    assert t.drop_target(1, t.visualItemRect(t.item(0)).center() - QPoint(0, 20)) == 0


def test_print_all_pages_to_pdf(v, tmp_path):
    from PyQt6.QtPrintSupport import QPrinter
    v.pdf_handler.rotate_page(1, 90)
    out = str(tmp_path / "print.pdf")
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(out)
    v.window_ref._print_document(printer, 0, 1)
    with fitz.open(out) as d:
        assert d.page_count == 2
        assert d[0].rect.width < d[0].rect.height and d[1].rect.width > d[1].rect.height


def test_every_menu_command_survives_without_document(window, monkeypatch):
    skip = {"quit", "open", "merge_folder", "about", "ai_settings"}
    for key, action in window.act.items():
        if key not in skip:
            action.setEnabled(True)
            action.trigger()


def test_theme_switch_keeps_icons(v):
    w = v.window_ref
    for mode in ("dark", "light", "system"):
        w.apply_theme(mode)
        assert not w.act["save"].icon().isNull()
        v.canvas.repaint()
