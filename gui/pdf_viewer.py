"""Page view: rendering, drawing tools, object editing and text selection.

Nothing here keeps a PyMuPDF object between two events. Objects are handled as
plain dictionaries (see core.pdf_annotations) and written back through
``PDFHandler.edit`` so that every change is one undo step.

While an object is dragged, resized, nudged or restyled it lives in
``_preview``: the page is rendered once without it and the changing object is
painted on top. ``flush()`` writes it into the document.
"""
import copy
import logging
import math

import fitz
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF,
                         QTextCursor)
from PyQt6.QtWidgets import QApplication, QMenu, QPlainTextEdit, QScrollArea, QToolTip, QWidget

from core import pdf_annotations as pa
from core.pdf_annotations import PDFAnnotations
from gui import theme
from gui.style_bar import build_ai_menu, rgb_to_qcolor

logger = logging.getLogger("pdf_viewer")

DRAW_TOOLS = ("note", "text", "highlight", "underline", "strikeout", "ink", "line", "arrow", "rect", "ellipse", "stamp")
MARGIN = 24                       # space around the page
MAX_BASE_PIXELS = 12_000_000      # larger pages are rendered in part (tile)
HANDLE = 9
DRAG_THRESHOLD = 4
MIN_SCALE, MAX_SCALE = 0.1, 10.0

BLACK, RED = (0.0, 0.0, 0.0), (0.85, 0.18, 0.13)
DEFAULT_STYLES = {
    "note": {"stroke": (1.0, 0.78, 0.0), "opacity": 1.0},
    "text": {"stroke": BLACK, "fill": None, "font": "sans", "size": 12, "bold": False, "align": 0, "opacity": 1.0},
    "highlight": {"stroke": (1.0, 0.92, 0.23), "opacity": 1.0},
    "underline": {"stroke": (0.07, 0.63, 0.31), "opacity": 1.0},
    "strikeout": {"stroke": RED, "opacity": 1.0},
    "ink": {"stroke": (0.18, 0.42, 0.87), "width": 2, "opacity": 1.0},
    "line": {"stroke": RED, "width": 2, "opacity": 1.0, "arrow": "none"},
    "arrow": {"stroke": RED, "width": 2, "opacity": 1.0, "arrow": "end"},
    "rect": {"stroke": RED, "fill": None, "width": 2, "opacity": 1.0},
    "ellipse": {"stroke": RED, "fill": None, "width": 2, "opacity": 1.0},
    "stamp": {"stroke": (0.07, 0.5, 0.2), "text": "ONAYLANDI", "font": "sans", "size": 22, "bold": True,
              "align": 1, "width": 2, "opacity": 1.0},
}
QT_FONTS = {"sans": ["Helvetica", "Arial", "Liberation Sans"], "serif": ["Times New Roman", "Liberation Serif"],
            "mono": ["Courier New", "Liberation Mono"]}


def kind_of_tool(tool):
    return "line" if tool == "arrow" else tool


class InlineEditor(QPlainTextEdit):
    """Text field placed directly on the page."""

    def __init__(self, viewer):
        super().__init__(viewer.canvas)
        self.viewer = viewer
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(lambda _: viewer.layout_editor())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            QTimer.singleShot(0, self.viewer.flush)      # not while Qt is inside this widget
            return
        super().keyPressEvent(event)


class PageCanvas(QWidget):
    """Paints the page; every event is handled by the viewer."""

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self.setObjectName("pageCanvas")
        self.setMouseTracking(True)

    def _forward(self, handler, event):
        # An exception escaping a Qt virtual method would abort the process.
        try:
            handler(event)
        except Exception as e:
            logger.exception(f"Error while handling viewer event: {e}")
            self.viewer.reset_interaction()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            self.viewer.paint_canvas(painter)
        except Exception as e:
            logger.exception(f"Paint error: {e}")
        finally:
            painter.end()

    def mousePressEvent(self, e):
        self._forward(self.viewer.on_press, e)

    def mouseMoveEvent(self, e):
        self._forward(self.viewer.on_move, e)

    def mouseReleaseEvent(self, e):
        self._forward(self.viewer.on_release, e)

    def mouseDoubleClickEvent(self, e):
        self._forward(self.viewer.on_double_click, e)

    def contextMenuEvent(self, e):
        self._forward(self.viewer.on_context_menu, e)


class PDFViewer(QScrollArea):
    overscrollNext = pyqtSignal()
    overscrollPrevious = pyqtSignal()
    selection_changed = pyqtSignal()          # object / page text selection
    tool_changed = pyqtSignal(str)
    page_edited = pyqtSignal(int)             # page index whose content changed
    zoom_changed = pyqtSignal()
    message = pyqtSignal(str)
    ai_requested = pyqtSignal(str, str)       # action, text

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("canvasArea")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.canvas = PageCanvas(self)
        self.setWidget(self.canvas)
        self.setWidgetResizable(True)

        self.pdf_handler = None
        self.current_page_index = -1
        self.current_scale = 1.0
        self.fit_mode = "width"               # "width", "page" or None
        self.page_size = (0.0, 0.0)           # visible (rotated) page, points
        self._rot = self._derot = fitz.Matrix(1, 1)
        self.rotation = 0

        self.specs: list[dict] = []
        self.selected: int | None = None      # xref
        self.tool = "select"
        self.keep_tool = False
        self.styles = copy.deepcopy(DEFAULT_STYLES)
        self.clipboard: dict | None = None

        self._base = None                     # QPixmap of the whole page
        self._tile = None                     # (QPixmap, QRectF in page points)
        self._words = None
        self.text_selection: list[tuple] = []
        self.search_hits: list[list] = []     # matches on this page
        self.search_current = -1
        self._preview = None                  # dict: xref, spec, label, image, origin
        self._action = None                   # current mouse action
        self.editor = None
        self._editing = None                  # dict: xref|None, spec
        self._overscroll = 0

        self._commit_timer = QTimer(self, singleShot=True, interval=350)
        self._commit_timer.timeout.connect(self._commit_preview)
        self._tile_timer = QTimer(self, singleShot=True, interval=60)
        self._tile_timer.timeout.connect(self._render_tile)
        self._fit_timer = QTimer(self, singleShot=True, interval=30)
        self._fit_timer.timeout.connect(self._apply_fit)
        self._overscroll_pause = QTimer(self, singleShot=True, interval=500)
        for bar in (self.verticalScrollBar(), self.horizontalScrollBar()):
            bar.valueChanged.connect(lambda _: self._need_tile() and self._tile_timer.start())

    # ============================================================== page state
    @property
    def has_page(self):
        return bool(self.pdf_handler and self.pdf_handler.is_valid_page(self.current_page_index))

    def selected_spec(self):
        if self._preview and self._preview["xref"] == self.selected:
            return self._preview["spec"]
        return next((s for s in self.specs if s["xref"] == self.selected), None)

    def display_page(self, pdf_handler, page_index, at_bottom=False):
        """Shows a page and drops everything that belonged to the previous one."""
        if self.pdf_handler is pdf_handler:
            self.flush()
        self.reset_interaction()
        self.pdf_handler = pdf_handler
        self.current_page_index = page_index
        self.reload()
        if self.fit_mode:
            self._apply_fit()
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum() if at_bottom else 0)

    def clear_display(self):
        self.reset_interaction()
        self.pdf_handler = None
        self.current_page_index = -1
        self.specs, self._base, self._tile, self._words = [], None, None, None
        self.page_size = (0.0, 0.0)
        self._update_canvas_size()

    def reset_interaction(self):
        """Forgets selection, running actions and an unfinished text edit."""
        self._commit_timer.stop()
        self._action = self._preview = self._editing = None
        self._close_editor()
        changed = self.selected is not None or bool(self.text_selection)
        self.selected, self.text_selection = None, []
        self.canvas.update()
        if changed:
            self.selection_changed.emit()

    def reload(self):
        """Reads the page again after its content changed."""
        self._words = None
        self.specs = []
        if self.has_page:
            page = self.pdf_handler.get_page(self.current_page_index)
            self.page_size = (page.rect.width, page.rect.height)
            self.rotation = page.rotation
            self._rot, self._derot = fitz.Matrix(page.rotation_matrix), fitz.Matrix(page.derotation_matrix)
            self.specs = self.pdf_handler.list_annotations(self.current_page_index)
            if self.selected not in [s["xref"] for s in self.specs]:
                self.selected = None
        self.render()

    # =============================================================== rendering
    def _dpr(self):
        return max(1.0, float(self.devicePixelRatioF()))

    def _base_scale(self):
        w, h = self.page_size
        full = w * h * (self.current_scale * self._dpr()) ** 2
        return self.current_scale * min(1.0, math.sqrt(MAX_BASE_PIXELS / full)) if full else self.current_scale

    def _need_tile(self):
        return self.has_page and self._base_scale() < self.current_scale * 0.999

    def _without_preview(self, render):
        """Calls ``render`` while the object being changed is hidden."""
        hidden = (self._preview or self._editing or {}).get("xref")
        if not hidden:
            return render()
        engine = self.pdf_handler.annotations
        engine.set_hidden(self.current_page_index, hidden, True)
        try:
            return render()
        finally:
            engine.set_hidden(self.current_page_index, hidden, False)

    def render(self):
        self._base = self._tile = None
        if self.has_page:
            self._base = self._without_preview(lambda: self.pdf_handler.get_page_pixmap(
                self.current_page_index, scale=self._base_scale(), dpr=self._dpr()))
            if self._need_tile():
                self._tile_timer.start()
        self._update_canvas_size()

    def _render_tile(self):
        """Sharp rendering of the visible part at high zoom levels."""
        if not self._need_tile():
            return
        o = self._origin()
        view = QRectF(self.horizontalScrollBar().value() - o.x(), self.verticalScrollBar().value() - o.y(),
                      self.viewport().width(), self.viewport().height())
        s = self.current_scale
        r = QRectF(view.x() / s, view.y() / s, view.width() / s, view.height() / s).intersected(
            QRectF(0, 0, *self.page_size))
        if r.isEmpty():
            return
        # Align to whole device pixels so that the tile covers the page exactly
        f = s * self._dpr()
        x0, y0 = math.floor(r.left() * f) / f, math.floor(r.top() * f) / f
        clip = (x0, y0, r.right(), r.bottom())
        pix = self._without_preview(lambda: self.pdf_handler.render_clip(self.current_page_index, s, self._dpr(), clip))
        if pix:
            size = pix.deviceIndependentSize()
            self._tile = (pix, QRectF(x0, y0, size.width() / s, size.height() / s))
            self.canvas.update()

    def _update_canvas_size(self):
        w, h = self.page_size
        s = self.current_scale
        self.canvas.setMinimumSize(QSize(math.ceil(w * s) + 2 * MARGIN, math.ceil(h * s) + 2 * MARGIN)
                                   if self.has_page else QSize(0, 0))
        self.canvas.update()
        self.layout_editor()

    # ============================================================= coordinates
    def _origin(self) -> QPointF:
        w, h = self.page_size
        s = self.current_scale
        return QPointF(max(MARGIN, round((self.canvas.width() - w * s) / 2)),
                       max(MARGIN, round((self.canvas.height() - h * s) / 2)))

    def to_pdf(self, pos, clamp=True) -> fitz.Point:
        """Canvas position -> unrotated PDF page coordinates."""
        o = self._origin()
        x, y = (pos.x() - o.x()) / self.current_scale, (pos.y() - o.y()) / self.current_scale
        if clamp:
            x, y = min(max(x, 0), self.page_size[0]), min(max(y, 0), self.page_size[1])
        return fitz.Point(x, y) * self._derot

    def to_screen(self, x, y) -> QPointF:
        p = fitz.Point(x, y) * self._rot
        return self._origin() + QPointF(p.x, p.y) * self.current_scale

    def rect_to_screen(self, rect) -> QRectF:
        r = fitz.Rect(rect)
        return QRectF(self.to_screen(r.x0, r.y0), self.to_screen(r.x1, r.y1)).normalized()

    def rect_to_pdf(self, qrect) -> fitz.Rect:
        a, b = self.to_pdf(qrect.topLeft(), clamp=False), self.to_pdf(qrect.bottomRight(), clamp=False)
        return fitz.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))

    # ================================================================ painting
    def paint_canvas(self, p):
        p.fillRect(self.canvas.rect(), QColor(theme.colors()["canvas"]))
        if not self._base:
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        o, s = self._origin(), self.current_scale
        page = QRectF(o.x(), o.y(), self.page_size[0] * s, self.page_size[1] * s)
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        p.drawRect(page.adjusted(-0.5, -0.5, 0.5, 0.5))
        p.drawPixmap(page, self._base, QRectF(self._base.rect()))
        if self._tile:
            pix, r = self._tile
            p.drawPixmap(QRectF(o.x() + r.x() * s, o.y() + r.y() * s, r.width() * s, r.height() * s),
                         pix, QRectF(pix.rect()))

        if self.search_hits:
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            for i, rects in enumerate(self.search_hits):
                p.setBrush(QColor("#FF9F43" if i == self.search_current else "#FFE58A"))
                for r in rects:
                    p.drawRect(self.rect_to_screen(r))
            p.restore()
        if self.text_selection:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._selection_color(80))
            for r in self._line_rects(self.text_selection):
                p.drawRect(self.rect_to_screen(r))

        if self._preview:
            self._paint_preview(p)
        if self._action and self._action["type"] == "draw" and self._action.get("spec"):
            self._paint_spec(p, self._action["spec"])
        spec = self.selected_spec()
        if spec and not self._editing:
            self._paint_selection(p, spec)

    @staticmethod
    def _selection_color(alpha=255):
        c = QColor("#2F6BDE")
        c.setAlpha(alpha)
        return c

    def _paint_preview(self, p):
        prev = self._preview
        spec = prev["spec"]
        if spec["kind"] in ("text", "stamp") and not spec.get("foreign"):
            self._paint_text(p, spec)
        elif prev.get("image"):
            image, rect = prev["image"]
            a, b = pa.bounds(prev["origin"]), pa.bounds(spec)
            moved = fitz.Rect(rect) + (b.x0 - a.x0, b.y0 - a.y0, b.x0 - a.x0, b.y0 - a.y0)
            p.drawImage(self.rect_to_screen(moved), image)
        else:
            self._paint_spec(p, spec)

    def _paint_text(self, p, spec):
        """Draws text/stamps with the real engine: what you see is what is saved."""
        key = repr({k: v for k, v in spec.items() if k not in ("rect", "xref")}) + \
            f"{fitz.Rect(spec['rect']).width:.1f}x{fitz.Rect(spec['rect']).height:.1f}@{self.current_scale}"
        cached = self._preview.get("text_image") if self._preview else None
        r = fitz.Rect(spec["rect"])
        if not cached or cached[0] != key:
            image, area = self._text_image(spec)
            cached = (key, image, (area.x0 - r.x0, area.y0 - r.y0, area.x1 - r.x0, area.y1 - r.y0))
            if self._preview:
                self._preview["text_image"] = cached
        d = cached[2]
        p.drawImage(self.rect_to_screen((r.x0 + d[0], r.y0 + d[1], r.x0 + d[2], r.y0 + d[3])), cached[1])

    def _text_image(self, spec):
        doc = fitz.open()
        try:
            w, h = self.page_size if self.rotation % 180 == 0 else self.page_size[::-1]
            page = doc.new_page(width=w, height=h)
            page.set_rotation(self.rotation)

            class Scratch:
                get_page = staticmethod(lambda _: page)
            engine = PDFAnnotations(Scratch())
            return self._annot_image(engine, 0, engine.create(0, spec))
        finally:
            page = None
            doc.close()

    def _annot_image(self, engine, pno, xref):
        f = min(self.current_scale * self._dpr(), 6)
        pix = engine.image(pno, xref, fitz.Matrix(f, f))
        image = QImage(pix.samples, pix.width, pix.height, pix.stride,
                       QImage.Format.Format_RGBA8888_Premultiplied).copy()
        area = fitz.Rect(pix.irect) / f * self._derot
        area.normalize()
        return image, area

    def _pen(self, spec):
        pen = QPen(rgb_to_qcolor(spec.get("stroke")) or QColor("black"),
                   max(1.0, (spec.get("width") or 1) * self.current_scale))
        if spec["kind"] == "ink":
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        else:
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return pen

    def _paint_spec(self, p, spec):
        kind = spec["kind"]
        p.save()
        p.setOpacity(spec.get("opacity", 1))
        p.setPen(self._pen(spec))
        p.setBrush(rgb_to_qcolor(spec.get("fill")) or Qt.BrushStyle.NoBrush)
        if kind == "rect":
            p.drawRect(self.rect_to_screen(spec["rect"]))
        elif kind == "ellipse":
            p.drawEllipse(self.rect_to_screen(spec["rect"]))
        elif kind in ("line", "polyline", "polygon"):
            pts = [self.to_screen(*pt) for pt in spec["points"]]
            if kind == "polygon":
                p.drawPolygon(QPolygonF(pts))
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolyline(QPolygonF(pts))
                if spec.get("arrow") in ("end", "both"):
                    self._paint_arrow(p, pts[-2], pts[-1])
                if spec.get("arrow") in ("start", "both"):
                    self._paint_arrow(p, pts[1], pts[0])
        elif kind == "ink":
            p.setBrush(Qt.BrushStyle.NoBrush)
            for stroke in spec["strokes"]:
                p.drawPolyline(QPolygonF([self.to_screen(*pt) for pt in stroke]))
        elif kind in pa.MARKUP_KINDS:
            color = rgb_to_qcolor(spec.get("stroke")) or QColor("yellow")
            quads = spec.get("quads") or []
            for i in range(0, len(quads), 4):
                r = self.rect_to_screen(fitz.Quad(*quads[i:i + 4]).rect)
                if kind == "highlight":
                    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
                    p.fillRect(r, color)
                else:
                    y = r.bottom() - 1 if kind != "strikeout" else r.center().y()
                    p.setPen(QPen(color, max(1.0, self.current_scale)))
                    p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        elif kind in ("text", "stamp"):
            p.setPen(QPen(self._selection_color(), 1, Qt.PenStyle.DashLine))
            p.setBrush(self._selection_color(20))
            p.drawRect(self.rect_to_screen(spec["rect"]))
        p.restore()

    def _paint_arrow(self, p, tail, tip):
        size = max(1.0, p.pen().widthF()) * 3 + 2 * self.current_scale
        angle = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
        wing = [tip - QPointF(math.cos(angle + a), math.sin(angle + a)) * size * 1.2 for a in (0.45, -0.45)]
        path = QPainterPath()
        path.addPolygon(QPolygonF([tip, *wing, tip]))
        p.fillPath(path, p.pen().color())

    def handles(self, spec) -> list[QPointF]:
        """Grab points on the canvas: line ends, or the 8 box handles."""
        if not pa.is_resizable(spec) or (spec.get("foreign") and spec["kind"] == "text"):
            return []
        if spec["kind"] in ("line", "polyline"):
            return [self.to_screen(*pt) for pt in spec["points"]]
        r = self._frame(spec)
        c = r.center()
        return [r.topLeft(), QPointF(c.x(), r.top()), r.topRight(), QPointF(r.right(), c.y()),
                r.bottomRight(), QPointF(c.x(), r.bottom()), r.bottomLeft(), QPointF(r.left(), c.y())]

    def _frame(self, spec) -> QRectF:
        return self.rect_to_screen(pa.bounds(spec))

    def _paint_selection(self, p, spec):
        p.save()
        color = self._selection_color()
        p.setBrush(Qt.BrushStyle.NoBrush)
        if spec["kind"] not in ("line", "polyline"):
            p.setPen(QPen(color, 1.2, Qt.PenStyle.SolidLine if pa.is_movable(spec) else Qt.PenStyle.DashLine))
            p.drawRect(self._frame(spec).adjusted(-2, -2, 2, 2) if not pa.is_resizable(spec) else self._frame(spec))
        p.setPen(QPen(color, 1.5))
        p.setBrush(QColor("white"))
        for h in self.handles(spec):
            p.drawEllipse(h, HANDLE / 2, HANDLE / 2)
        p.restore()

    # ============================================================= hit testing
    def _handle_at(self, pos) -> int:
        spec = self.selected_spec()
        if spec:
            for i, h in enumerate(self.handles(spec)):
                if abs(h.x() - pos.x()) <= HANDLE and abs(h.y() - pos.y()) <= HANDLE:
                    return i
        return -1

    def hit(self, pos):
        """(spec, solid) of the topmost object. ``solid`` is False inside empty
        shapes and on text markup, where the page text stays selectable."""
        pt = self.to_pdf(pos, clamp=False)
        tol = 5 / self.current_scale
        soft = None
        for spec in reversed(self.specs):
            half = (spec.get("width") or 0) / 2 + tol
            kind = spec["kind"]
            if kind in pa.VERTEX_KINDS and not (kind == "polygon" and spec.get("fill")):
                lines = spec["strokes"] if kind == "ink" else [spec["points"] + spec["points"][:1] * (kind == "polygon")]
                if any(_distance(pt, a, b) <= half for ln in lines for a, b in zip(ln, ln[1:] or ln)):
                    return spec, True
                continue
            r = pa.bounds(spec)
            if not (r.x0 - half <= pt.x <= r.x1 + half and r.y0 - half <= pt.y <= r.y1 + half):
                continue
            if kind in pa.MARKUP_KINDS:
                soft = soft or spec
            elif kind in ("rect", "ellipse") and not spec.get("fill"):
                if kind == "rect":
                    inside = r.x0 + half < pt.x < r.x1 - half and r.y0 + half < pt.y < r.y1 - half
                    border = not inside
                else:
                    c, a, b = (r.tl + r.br) / 2, max(r.width / 2, .1), max(r.height / 2, .1)
                    d = math.hypot((pt.x - c.x) / a, (pt.y - c.y) / b)
                    border = abs(d - 1) * min(a, b) <= half
                    if d > 1 and not border:
                        continue
                if border:
                    return spec, True
                soft = soft or spec
            else:
                return spec, True
        return soft, False

    # =========================================================== page text
    def words(self):
        if self._words is None:
            page = self.pdf_handler.get_page(self.current_page_index) if self.has_page else None
            self._words = page.get_text("words") if page is not None else []
        return self._words

    def _word_at(self, pt, near=True):
        best, best_d = None, None
        for i, w in enumerate(self.words()):
            dx = max(w[0] - pt.x, 0, pt.x - w[2])
            dy = max(w[1] - pt.y, 0, pt.y - w[3])
            if dx == 0 and dy == 0:
                return i
            d = dx + dy * 4                       # prefer words on the same line
            if best_d is None or d < best_d:
                best, best_d = i, d
        return best if near else None

    def _words_between(self, a, b):
        """Words from point a to point b in reading order."""
        i, j = self._word_at(a), self._word_at(b)
        if i is None:
            return []
        return self.words()[min(i, j):max(i, j) + 1]

    @staticmethod
    def _line_rects(words):
        lines = {}
        for w in words:
            r = fitz.Rect(w[:4])
            key = (w[5], w[6])
            lines[key] = lines[key] | r if key in lines else r
        return list(lines.values())

    def selected_text(self) -> str:
        out, last = [], None
        for w in self.text_selection:
            if last is not None:
                out.append(" " if (w[5], w[6]) == last else "\n")
            out.append(w[4])
            last = (w[5], w[6])
        return "".join(out)

    def set_search_hits(self, hits, current=-1, scroll=False):
        self.search_hits, self.search_current = hits, current
        if scroll and 0 <= current < len(hits):
            c = self.rect_to_screen(hits[current][0]).center().toPoint()
            self.ensureVisible(c.x(), c.y(), 80, self.viewport().height() // 3)
        self.canvas.update()

    def _set_text_selection(self, words):
        if words != self.text_selection:
            self.text_selection = words
            self.canvas.update()

    # =================================================================== tools
    def set_tool(self, tool):
        self.flush()
        self.tool = tool
        self._action = None
        if tool != "select":
            self.select(None)
        self._set_text_selection([])
        self.canvas.setCursor(Qt.CursorShape.ArrowCursor if tool == "select" else
                              Qt.CursorShape.IBeamCursor if tool in ("highlight", "underline", "strikeout", "text")
                              else Qt.CursorShape.CrossCursor)
        self.tool_changed.emit(tool)

    def select(self, xref):
        if xref != self.selected or self.text_selection:
            self.selected = xref
            self.text_selection = []
            self.canvas.update()
            self.selection_changed.emit()

    def cancel(self):
        """Escape: leaves the innermost thing that is going on."""
        if self._editing:
            self._cancel_edit()
        elif self._action:
            self._action = None
            if self._preview:
                self._preview = None
                self.render()
            self.canvas.update()
        elif self.tool != "select":
            self.set_tool("select")
        else:
            self.flush()
            self.select(None)

    def apply_style(self, changes):
        """Style change from the bar: for the edited/selected object or the tool."""
        if self._editing:
            self._editing["spec"].update(changes)
            self._remember_style(self._editing["spec"], changes)
            self._style_editor()
            self.layout_editor()
            return
        spec = self.selected_spec()
        if spec is None:
            if self.tool in self.styles:
                self.styles[self.tool].update(changes)
            return
        new = copy.deepcopy(spec)
        new.update(changes)
        if new["kind"] == "stamp" and ("text" in changes or "size" in changes):
            w, h = pa.stamp_size(new)
            r = self.rect_to_screen(new["rect"])
            c, s = r.center(), self.current_scale
            new["rect"] = list(self.rect_to_pdf(QRectF(c.x() - w * s / 2, c.y() - h * s / 2, w * s, h * s)))
        elif new["kind"] == "text":
            new = self.pdf_handler.annotations.fit_text(self.current_page_index, new)
        self._remember_style(new, changes)
        self._start_preview(spec, "Biçim değiştirme")
        self._preview["spec"] = new
        self._preview["restyled"] = True
        if not (new["kind"] in ("text", "stamp") or new["kind"] in pa.VERTEX_KINDS + ("rect", "ellipse")):
            self._commit_preview()
        else:
            self._commit_timer.start()
            self.canvas.update()

    def _remember_style(self, spec, changes):
        """The next object of this kind starts with the style chosen last."""
        tool = "arrow" if spec["kind"] == "line" and spec.get("arrow", "none") != "none" else spec["kind"]
        if tool in self.styles:
            self.styles[tool].update({k: v for k, v in changes.items() if k in self.styles[tool]
                                      and not (k == "arrow" and tool in ("line", "arrow"))})

    # ================================================================= changes
    def _edit(self, label, fn, *args):
        """One undoable change of the page; returns the callable's result."""
        if not self.has_page:
            return None
        page = self.current_page_index
        result = self.pdf_handler.edit(label, fn, page, *args, page=page)
        if self.pdf_handler.last_error:
            self.message.emit(self.pdf_handler.last_error)
        return result

    def _changed(self, select=None):
        self.selected = select
        self.reload()
        self.page_edited.emit(self.current_page_index)
        self.selection_changed.emit()

    def add(self, spec, label=None):
        xref = self._edit(label or f"{pa.KIND_LABELS.get(spec['kind'], 'Nesne')} ekleme",
                          self.pdf_handler.annotations.create, spec)
        self._changed(xref)
        return xref

    def _start_preview(self, spec, label):
        if self._preview and self._preview["xref"] == spec["xref"]:
            return
        self._preview = {"xref": spec["xref"], "origin": copy.deepcopy(spec), "spec": copy.deepcopy(spec), "label": label}
        if spec["kind"] in ("note", "other") or spec.get("foreign"):
            self._preview["image"] = self._annot_image(self.pdf_handler.annotations, self.current_page_index, spec["xref"])
        self.render()

    def _commit_preview(self):
        self._commit_timer.stop()
        prev, self._preview = self._preview, None
        if not prev:
            return
        spec = prev["spec"]
        if spec == prev["origin"]:
            self.render()
            return
        if spec.get("foreign"):
            if prev.get("restyled"):
                spec.pop("foreign")
            else:
                spec["_moved_only"] = True
        engine = self.pdf_handler.annotations
        xref = self._edit(prev["label"], engine.update, prev["xref"], spec)
        self._changed(xref if xref is not None else prev["xref"])

    def flush(self):
        """Writes a running text edit or pending change into the document."""
        if self._editing:
            self._finish_edit()
        self._commit_preview()

    def delete_selected(self):
        self.flush()
        if self.selected is not None:
            self._edit("Nesne silme", self.pdf_handler.annotations.delete, self.selected)
            self._changed()

    def restack_selected(self, to_front):
        self.flush()
        if self.selected is not None:
            xref = self.selected
            self._edit("Öne getirme" if to_front else "Arkaya gönderme", self.pdf_handler.annotations.restack, xref, to_front)
            self._changed(xref)

    def copy(self):
        self.flush()
        if self.text_selection:
            QApplication.clipboard().setText(self.selected_text())
            self.message.emit("Metin kopyalandı.")
        elif self.selected_spec() and self.selected_spec()["kind"] not in pa.MARKUP_KINDS + ("other",):
            self.clipboard = copy.deepcopy(self.selected_spec())
            self.message.emit("Nesne kopyalandı.")

    def paste(self):
        self.flush()
        if self.clipboard and self.has_page:
            self.clipboard = pa.translated(self.clipboard, 12, 12)
            r, page = pa.bounds(self.clipboard), fitz.Rect(0, 0, *self.page_size) * self._derot
            page.normalize()
            if not r.intersects(page):           # copied from a larger page
                self.clipboard = pa.translated(self.clipboard, page.x0 + 40 - r.x0, page.y0 + 40 - r.y0)
            spec = copy.deepcopy(self.clipboard)
            spec.pop("foreign", None)
            self.add(spec, "Yapıştırma")

    def duplicate(self):
        spec = self.selected_spec()
        if spec and spec["kind"] not in pa.MARKUP_KINDS + ("other",):
            self.copy()
            self.paste()

    def mark_text(self, kind, words=None):
        words = words or self.text_selection
        quads = [tuple(q) for r in self._line_rects(words) for q in r.quad]
        if quads:
            self.text_selection = []
            self.add({"kind": kind, "rect": [0, 0, 1, 1], "quads": quads, **self.styles[kind]})

    # =========================================================== mouse handling
    def on_press(self, e):
        self.setFocus()
        if not self.has_page or e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        if self._editing:
            self._finish_edit()
            self._action = {"type": "ignore"}    # this click only ends the edit
            return
        if self.tool == "select":
            self._press_select(pos)
        else:
            self._press_draw(pos)

    def _press_select(self, pos):
        handle = self._handle_at(pos)
        if handle < 0:
            self._commit_preview()
        spec = self.selected_spec()
        if handle >= 0:
            self._action = {"type": "resize", "handle": handle, "start": pos, "spec0": copy.deepcopy(spec),
                            "frame": self._frame(spec)}
            return
        spec, solid = self.hit(pos)
        over_text = self._word_at(self.to_pdf(pos), near=False) is not None
        if spec and (solid or not over_text):
            self.select(spec["xref"])
            self._action = {"type": "move", "start": pos, "spec0": copy.deepcopy(spec)}
        else:
            self.select(None)
            self._action = {"type": "text", "start": pos, "hit": spec}

    def _press_draw(self, pos):
        pt = self.to_pdf(pos)
        o, s = self._origin(), self.current_scale
        if not QRectF(o.x(), o.y(), self.page_size[0] * s, self.page_size[1] * s).contains(pos):
            return
        self._action = {"type": "draw", "start": pos, "pt": pt}
        if self.tool == "ink":
            self._action["spec"] = {"kind": "ink", "rect": [0, 0, 1, 1], "strokes": [[(pt.x, pt.y)]], **self.styles["ink"]}

    def on_move(self, e):
        if not self.has_page:
            return
        pos, act = e.position(), self._action
        if not act:
            self._hover(pos)
            return
        delta = pos - act.get("start", pos)
        if not act.get("moved"):
            if delta.manhattanLength() < DRAG_THRESHOLD or act["type"] == "ignore":
                return
            act["moved"] = True
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if act["type"] == "move":
            if pa.is_movable(act["spec0"]):
                self._start_preview(act["spec0"], "Taşıma")
                self._preview["spec"] = self._moved(act["spec0"], delta, shift)
        elif act["type"] == "resize":
            self._start_preview(act["spec0"], "Boyutlandırma")
            self._preview["spec"] = self._resized(act, pos, shift)
        elif act["type"] == "text":
            self._set_text_selection(self._words_between(self.to_pdf(act["start"]), self.to_pdf(pos)))
        elif act["type"] == "draw":
            self._drag_draw(act, pos, shift)
        self.canvas.update()

    def _moved(self, spec, delta, straight):
        if straight:
            delta = QPointF(delta.x(), 0) if abs(delta.x()) > abs(delta.y()) else QPointF(0, delta.y())
        a, b = self.to_pdf(QPointF(0, 0), clamp=False), self.to_pdf(delta, clamp=False)
        # Keep at least a corner of the object on the page
        r = self._frame(spec).translated(delta)
        o, s = self._origin(), self.current_scale
        page = QRectF(o.x(), o.y(), self.page_size[0] * s, self.page_size[1] * s).adjusted(10, 10, -10, -10)
        fix = QPointF(max(0, page.left() - r.right()) - max(0, r.left() - page.right()),
                      max(0, page.top() - r.bottom()) - max(0, r.top() - page.bottom()))
        c = self.to_pdf(fix, clamp=False)
        return pa.translated(spec, b.x - a.x + c.x - a.x, b.y - a.y + c.y - a.y)

    def _resized(self, act, pos, keep_ratio):
        spec, i = act["spec0"], act["handle"]
        if spec["kind"] in ("line", "polyline"):
            out = copy.deepcopy(spec)
            if keep_ratio and len(spec["points"]) == 2:
                pos = _snap45(self.to_screen(*spec["points"][1 - i]), pos)
            pt = self.to_pdf(pos)
            out["points"][i] = (pt.x, pt.y)
            return out
        r, low = QRectF(act["frame"]), 6.0
        ratio = r.height() / r.width() if r.width() else 1
        if i in (0, 6, 7):
            r.setLeft(min(pos.x(), r.right() - low))
        if i in (2, 3, 4):
            r.setRight(max(pos.x(), r.left() + low))
        if i in (0, 1, 2):
            r.setTop(min(pos.y(), r.bottom() - low))
        if i in (4, 5, 6):
            r.setBottom(max(pos.y(), r.top() + low))
        if i % 2 == 0 and (keep_ratio or spec["kind"] == "stamp"):
            h = r.width() * ratio
            if i in (0, 2):
                r.setTop(r.bottom() - h)
            else:
                r.setBottom(r.top() + h)
        out = pa.resized(spec, self.rect_to_pdf(r))
        if spec["kind"] == "stamp":
            w0, h0 = pa.stamp_size(dict(spec, size=100))
            s = self.current_scale
            out["size"] = max(4, round(min(r.width() / s / w0, r.height() / s / h0) * 100, 1))
        elif spec["kind"] == "text":
            out = self.pdf_handler.annotations.fit_text(self.current_page_index, out)
        return out

    def _drag_draw(self, act, pos, shift):
        tool, a, b = self.tool, act["start"], pos
        style = self.styles[tool]
        if tool == "ink":
            pt = self.to_pdf(pos)
            act["spec"]["strokes"][0].append((pt.x, pt.y))
        elif tool in ("line", "arrow"):
            end = self.to_pdf(_snap45(a, b) if shift else b)
            act["spec"] = {"kind": "line", "rect": [0, 0, 1, 1], "points": [tuple(act["pt"]), tuple(end)], **style}
        elif tool in ("rect", "ellipse", "text"):
            if shift:
                d = max(abs(b.x() - a.x()), abs(b.y() - a.y()))
                b = QPointF(a.x() + math.copysign(d, b.x() - a.x()), a.y() + math.copysign(d, b.y() - a.y()))
            p0, p1 = act["pt"], self.to_pdf(b)
            r = fitz.Rect(p0, p1)
            r.normalize()
            act["spec"] = {"kind": tool, "rect": list(r), **style}
        elif tool in ("highlight", "underline", "strikeout"):
            words = self._words_between(act["pt"], self.to_pdf(pos)) if act.get("on_text", self._near_text(act)) else []
            act["words"] = words
            if words:
                quads = [tuple(q) for r in self._line_rects(words) for q in r.quad]
            else:                                    # scanned page: mark an area
                r = fitz.Rect(act["pt"], self.to_pdf(pos))
                r.normalize()
                quads = [tuple(q) for q in r.quad]
            act["spec"] = {"kind": tool, "rect": [0, 0, 1, 1], "quads": quads, **style}

    def _near_text(self, act):
        """Did the marking start on (or right next to) text?"""
        i = self._word_at(act["pt"])
        near = False
        if i is not None:
            r = fitz.Rect(self.words()[i][:4]) + (-20, -6, 20, 6)
            near = act["pt"] in r
        act["on_text"] = near
        return near

    def on_release(self, e):
        act, self._action = self._action, None
        if not act or e.button() != Qt.MouseButton.LeftButton:
            return
        moved = act.get("moved")
        if act["type"] in ("move", "resize"):
            if moved:
                self._commit_preview()
        elif act["type"] == "text":
            if not moved and act["hit"]:
                self.select(act["hit"]["xref"])
            elif self.text_selection:
                self.selection_changed.emit()
        elif act["type"] == "draw":
            self._finish_draw(act, moved)
        self.canvas.update()

    def _finish_draw(self, act, moved):
        tool, spec, pt = self.tool, act.get("spec"), act["pt"]
        if tool == "note":
            self._after_draw(tool)
            self._begin_edit({"kind": "note", "rect": [pt.x, pt.y, pt.x + pa.NOTE_SIZE, pt.y + pa.NOTE_SIZE],
                              "text": "", **self.styles["note"]}, None)
        elif tool == "text":
            style = self.styles["text"]
            if not spec or pa.bounds(spec).width < 20:
                o, s = self._origin(), self.current_scale
                left, top = act["start"].x(), act["start"].y() - style["size"] * s * 0.7
                width = max(80, min(240, self.page_size[0] - (left - o.x()) / s - 10))
                rect = self.rect_to_pdf(QRectF(left, top, width * s, style["size"] * 1.4 * s))
                spec = {"kind": "text", "rect": list(rect), **style}
            self._after_draw(tool)
            self._begin_edit(dict(spec, text=""), None)
        elif tool == "stamp":
            style = self.styles["stamp"]
            w, h = pa.stamp_size(style)
            s, c = self.current_scale, act["start"]
            r = self.rect_to_pdf(QRectF(c.x() - w * s / 2, c.y() - h * s / 2, w * s, h * s))
            self._after_draw(tool, self.add({"kind": "stamp", "rect": list(r), **style}))
        elif tool == "ink":
            spec["strokes"] = [_simplify(st, 0.35 / self.current_scale) for st in spec["strokes"]]
            if len(spec["strokes"][0]) == 1:             # a dot
                x, y = spec["strokes"][0][0]
                spec["strokes"][0].append((x + 0.1, y + 0.1))
            self.add(spec)
            self.select(None)
        elif moved and spec:
            self.add(spec)
            if tool in ("highlight", "underline", "strikeout"):
                self.select(None)
            else:
                self._after_draw(tool, self.selected)

    def _after_draw(self, tool, xref=None):
        """Returns to the select tool so that the new object can be adjusted."""
        if self.keep_tool:
            self.select(None)
            return
        if self.tool != "select":
            self.set_tool("select")
        if xref is not None:
            self.select(xref)

    def _hover(self, pos):
        if self.tool != "select" or self._editing:
            return
        spec = self.selected_spec()
        i = self._handle_at(pos)
        C = Qt.CursorShape
        if i >= 0:
            shape = C.CrossCursor if spec["kind"] in ("line", "polyline") else \
                (C.SizeFDiagCursor, C.SizeVerCursor, C.SizeBDiagCursor, C.SizeHorCursor)[i % 4]
        else:
            over, solid = self.hit(pos)
            on_text = self._word_at(self.to_pdf(pos), near=False) is not None
            if over and (solid or not on_text):
                shape = C.SizeAllCursor if pa.is_movable(over) else C.PointingHandCursor
            else:
                shape = C.IBeamCursor if on_text else C.ArrowCursor
            tip = over["text"] if over and over["kind"] in ("note", *pa.MARKUP_KINDS) else ""
            if tip:
                QToolTip.showText(self.canvas.mapToGlobal(pos.toPoint()), tip, self.canvas)
            else:
                QToolTip.hideText()
        self.canvas.setCursor(shape)

    def on_double_click(self, e):
        self._action = {"type": "ignore"}
        if not self.has_page or self._editing or e.button() != Qt.MouseButton.LeftButton or self.tool != "select":
            return
        spec, _ = self.hit(e.position())
        if spec and spec["kind"] in ("text", "stamp", "note"):
            self.edit_selected(spec["xref"])
        elif not spec or spec["kind"] in pa.MARKUP_KINDS + ("rect", "ellipse"):
            i = self._word_at(self.to_pdf(e.position()), near=False)
            if i is not None:
                self.select(None)
                self._set_text_selection([self.words()[i]])
                self.selection_changed.emit()

    def on_context_menu(self, e):
        if not self.has_page:
            return
        self.flush()
        self._action = None
        spec, solid = self.hit(QPointF(e.pos()))
        menu = QMenu(self)
        if self.text_selection and not solid:
            menu.addAction(theme.icon("copy"), "Kopyala", self.copy)
            for kind, text in (("highlight", "Vurgula"), ("underline", "Altını çiz"), ("strikeout", "Üstünü çiz")):
                menu.addAction(theme.icon(kind), text, lambda k=kind: self.mark_text(k))
            text = self.selected_text()
            menu.addMenu(build_ai_menu(menu, lambda a: self.ai_requested.emit(a, text)))
        elif spec:
            self.select(spec["xref"])
            kind = spec["kind"]
            if kind in ("text", "stamp", "note"):
                menu.addAction(theme.icon("edit"), "Metni düzenle", lambda: self.edit_selected())
            if kind not in pa.MARKUP_KINDS + ("other",):
                menu.addAction(theme.icon("copy"), "Çoğalt", self.duplicate)
            menu.addAction(theme.icon("front"), "Öne getir", lambda: self.restack_selected(True))
            menu.addAction(theme.icon("back"), "Arkaya gönder", lambda: self.restack_selected(False))
            menu.addSeparator()
            menu.addAction(theme.icon("trash"), "Sil", self.delete_selected)
        elif self.clipboard:
            menu.addAction("Nesneyi yapıştır", self.paste)
        if not menu.isEmpty():
            menu.exec(e.globalPos())
        menu.deleteLater()

    # ============================================================= inline text
    def edit_selected(self, xref=None):
        if xref is not None:
            self.select(xref)
        self._commit_preview()
        spec = self.selected_spec()
        if spec and spec["kind"] in ("text", "stamp", "note") and not spec.get("locked"):
            self._begin_edit(copy.deepcopy(spec), spec["xref"])

    def _begin_edit(self, spec, xref):
        self._editing = {"xref": xref, "spec": spec, "text0": spec.get("text", "")}
        self.editor = InlineEditor(self)
        if spec["kind"] == "note":
            self.editor.setPlaceholderText("Notunuzu yazın…")
        self.editor.setPlainText(spec.get("text", ""))
        self._style_editor()
        self.editor.moveCursor(QTextCursor.MoveOperation.End)
        if xref and spec["kind"] != "note":
            self.render()                     # hide the original below the editor
        self.layout_editor()
        self.editor.show()
        self.editor.setFocus()
        self.selection_changed.emit()
        self.message.emit("Bitirmek için dışarı tıklayın veya Ctrl+Enter; vazgeçmek için Esc.")

    def _style_editor(self):
        spec = self._editing["spec"]
        c = theme.colors()
        if spec["kind"] == "note":
            self.editor.setStyleSheet("background: #FFF8D6; color: #2B2617; border: 1px solid #D9B93B;"
                                      "border-radius: 6px; padding: 8px;")
            return
        font = QFont()
        font.setFamilies(QT_FONTS[spec.get("font") or "sans"])
        font.setPixelSize(max(4, round(spec["size"] * self.current_scale)))
        font.setBold(bool(spec.get("bold")))
        self.editor.setFont(font)
        fg = rgb_to_qcolor(spec.get("stroke")) or QColor("black")
        bg = rgb_to_qcolor(spec.get("fill")) or QColor("white")
        pad = max(0, round(pa.TEXT_PAD * self.current_scale) - 1)
        self.editor.setStyleSheet(f"QPlainTextEdit {{ background: {bg.name()}; color: {fg.name()}; border-radius: 0;"
                                  f"border: 1px solid {c['accent']}; padding: {pad}px; }}")
        option = self.editor.document().defaultTextOption()
        option.setAlignment((Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignHCenter,
                             Qt.AlignmentFlag.AlignRight)[spec.get("align") or 0])
        self.editor.document().setDefaultTextOption(option)

    def layout_editor(self):
        """Keeps the text field on its place while zooming and typing."""
        if not (self.editor and self._editing):
            return
        spec = self._editing["spec"]
        r = self.rect_to_screen(spec["rect"])
        if spec["kind"] == "note":
            r = QRectF(r.right() + 6, r.top(), 260, 130)
            r.moveLeft(max(0, min(r.left(), self.canvas.width() - r.width() - 8)))
            r.moveTop(max(0, min(r.top(), self.canvas.height() - r.height() - 8)))
        else:
            if self.editor.font().pixelSize() != max(4, round(spec["size"] * self.current_scale)):
                self._style_editor()
            lines = self.editor.document().size().height()
            need = (lines + 0.3) * self.editor.fontMetrics().lineSpacing() + 2 * pa.TEXT_PAD * self.current_scale
            r.setHeight(max(r.height(), need))
        self.editor.setGeometry(r.toAlignedRect())

    def _close_editor(self):
        if self.editor:
            editor, self.editor = self.editor, None
            editor.hide()
            editor.deleteLater()
            self.setFocus()
            self.message.emit("")

    def _cancel_edit(self):
        self._editing = None
        self._close_editor()
        self.render()
        self.selection_changed.emit()

    def _finish_edit(self):
        edit = self._editing
        text = self.editor.toPlainText().rstrip()
        spec, xref = edit["spec"], edit["xref"]
        self._editing = None
        self._close_editor()
        original = next((s for s in self.specs if s["xref"] == xref), None)
        spec["text"] = text
        engine = self.pdf_handler.annotations
        if not text.strip():
            if xref is None:
                self.render()
                self.selection_changed.emit()
            else:                                 # emptied: remove the object
                self._edit("Nesne silme", engine.delete, xref)
                self._changed()
            return
        if original is not None and original == spec:
            self.render()
            self.selection_changed.emit()
            return
        spec.pop("foreign", None)
        if spec["kind"] == "text":
            spec = engine.fit_text(self.current_page_index, spec)
        elif spec["kind"] == "stamp" and text != edit["text0"]:
            w, h = pa.stamp_size(spec)
            c, s = self.rect_to_screen(spec["rect"]).center(), self.current_scale
            spec["rect"] = list(self.rect_to_pdf(QRectF(c.x() - w * s / 2, c.y() - h * s / 2, w * s, h * s)))
        if xref is None:
            self.add(spec)
        else:
            new = self._edit("Metin düzenleme", engine.update, xref, spec)
            self._changed(new if new is not None else xref)

    # ================================================================ keyboard
    def keyPressEvent(self, e):
        try:
            step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            move = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                    Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}.get(e.key())
            spec = self.selected_spec()
            if move and spec and not self._editing and pa.is_movable(spec):
                self._start_preview(spec, "Taşıma")
                s = self.current_scale
                self._preview["spec"] = self._moved(self._preview["spec"], QPointF(move[0] * s, move[1] * s), False)
                self._commit_timer.start()
                self.canvas.update()
                return
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_F2) and spec:
                self.edit_selected()
                return
            if move and move[0] and not self.horizontalScrollBar().maximum():
                (self.overscrollNext if move[0] > 0 else self.overscrollPrevious).emit()
                return
        except Exception as ex:
            logger.exception(f"Key error: {ex}")
            return
        super().keyPressEvent(e)

    # ============================================================ zoom & scroll
    def set_scale(self, scale, anchor=None, keep_fit=False):
        """Zooms; ``anchor`` (viewport position) stays under the cursor."""
        if not keep_fit:
            self.fit_mode = None
        scale = max(MIN_SCALE, min(float(scale), MAX_SCALE))
        if not self.has_page:
            self.current_scale = scale
            self.zoom_changed.emit()
            return
        if abs(scale - self.current_scale) < 1e-4:
            self.zoom_changed.emit()
            return
        anchor = QPointF(anchor if anchor is not None else self.viewport().rect().center())
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        o = self._origin()
        px = (h.value() + anchor.x() - o.x()) / self.current_scale
        py = (v.value() + anchor.y() - o.y()) / self.current_scale
        self.current_scale = scale
        self.render()
        # The scroll range must be up to date before scrolling
        self.canvas.resize(self.canvas.minimumSize().expandedTo(self.viewport().size()))
        QApplication.sendEvent(self, QEvent(QEvent.Type.LayoutRequest))
        o = self._origin()
        h.setValue(round(px * scale + o.x() - anchor.x()))
        v.setValue(round(py * scale + o.y() - anchor.y()))
        self.layout_editor()
        self.zoom_changed.emit()

    def zoom_in(self):
        self.set_scale(self.current_scale * 1.2)

    def zoom_out(self):
        self.set_scale(self.current_scale / 1.2)

    def set_fit(self, mode):
        self.fit_mode = mode
        self._apply_fit()

    def _apply_fit(self):
        w, h = self.page_size
        if not (self.fit_mode and w and h):
            return
        # Always reserve the scroll bar so that fitting does not oscillate
        vw = self.width() - 2 * MARGIN - self.verticalScrollBar().sizeHint().width()
        scale = vw / w
        if self.fit_mode == "page":
            scale = min(scale, (self.height() - 2 * MARGIN - 2) / h)
        self.set_scale(scale, anchor=QPoint(self.viewport().width() // 2, 0), keep_fit=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fit_mode:
            self._fit_timer.start()
        elif self._need_tile():
            self._tile_timer.start()

    def viewportEvent(self, e):
        try:
            if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                self.set_scale(self.current_scale * (1 + e.value()), anchor=e.position())
                return True
        except Exception as ex:
            logger.exception(f"Gesture error: {ex}")
        return super().viewportEvent(e)

    def wheelEvent(self, e):
        try:
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = e.angleDelta().y() or e.pixelDelta().y()
                if delta:
                    self.set_scale(self.current_scale * 1.0015 ** delta,
                                   anchor=self.viewport().mapFromGlobal(e.globalPosition()))
                e.accept()
                return
            if self._scroll_past_end(e):
                e.accept()
                return
        except Exception as ex:
            logger.exception(f"Wheel error: {ex}")
        super().wheelEvent(e)

    def _scroll_past_end(self, e):
        """Scrolling on at the end of a page turns the page."""
        delta = e.angleDelta().y()
        bar = self.verticalScrollBar()
        at_end = (delta < 0 and bar.value() == bar.maximum()) or (delta > 0 and bar.value() == bar.minimum())
        if not at_end or self._overscroll * delta < 0:
            self._overscroll = 0
        if not at_end:
            return False
        # Trackpad momentum must not flip through several pages
        if e.phase() == Qt.ScrollPhase.ScrollMomentum or self._overscroll_pause.isActive():
            return True
        self._overscroll += delta
        if abs(self._overscroll) >= 240:
            self._overscroll = 0
            self._overscroll_pause.start()
            (self.overscrollNext if delta < 0 else self.overscrollPrevious).emit()
        return True


# ==================================================================== geometry
def _distance(p, a, b):
    """Distance of point p from segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = max(0, min(1, ((p.x - a[0]) * dx + (p.y - a[1]) * dy) / length)) if length else 0
    return math.hypot(p.x - a[0] - t * dx, p.y - a[1] - t * dy)


def _snap45(a, b):
    """Moves b so that the line a-b has a multiple of 45 degrees."""
    d = b - a
    length = math.hypot(d.x(), d.y())
    angle = round(math.atan2(d.y(), d.x()) / (math.pi / 4)) * math.pi / 4
    return QPointF(a.x() + length * math.cos(angle), a.y() + length * math.sin(angle))


def _simplify(points, tolerance):
    """Ramer-Douglas-Peucker: removes points that do not change the stroke."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        best, index = tolerance, None
        for k in range(i + 1, j):
            d = _distance(fitz.Point(points[k]), points[i], points[j])
            if d > best:
                best, index = d, k
        if index is not None:
            keep.add(index)
            stack += [(i, index), (index, j)]
    return [points[k] for k in sorted(keep)]
