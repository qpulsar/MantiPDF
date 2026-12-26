import logging

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from gui import theme

logger = logging.getLogger("thumbnail_view")

PIXMAP_ROLE = Qt.ItemDataRole.UserRole + 1
STALE_ROLE = Qt.ItemDataRole.UserRole + 2


class ThumbnailDelegate(QStyledItemDelegate):
    """Page image with its number below, centred in the panel."""

    def sizeHint(self, option, index):
        return QSize(120, ThumbnailView.BOX.height() + 36)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        c = theme.colors()
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c["accent_soft"] if selected else c["hover"]))
            painter.drawRoundedRect(r.adjusted(8, 3, -8, -3), 8, 8)
        box = QRect(r.center().x() - ThumbnailView.BOX.width() // 2, r.top() + 10,
                    ThumbnailView.BOX.width(), ThumbnailView.BOX.height())
        pix = index.data(PIXMAP_ROLE)
        size = (pix.deviceIndependentSize().toSize() if pix else QSize(92, 130)).scaled(
            box.size(), Qt.AspectRatioMode.KeepAspectRatio)
        page = QRect(box.center().x() - size.width() // 2, box.center().y() - size.height() // 2,
                     size.width(), size.height())
        painter.fillRect(page, QColor("white"))
        if pix:
            painter.drawPixmap(page, pix)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(c["accent"] if selected else c["border"]), 2 if selected else 1))
        painter.drawRect(page)
        painter.setPen(QColor(c["text"] if selected else c["muted"]))
        painter.drawText(QRect(r.left(), box.bottom() + 2, r.width(), 20), Qt.AlignmentFlag.AlignCenter,
                         str(index.row() + 1))
        painter.restore()


class ThumbnailView(QListWidget):
    """Page thumbnails with drag-and-drop reordering.

    Only visible pages are rendered, in small steps, so large documents open
    at once. The view never moves items itself on drop: it reports the move
    (``page_moved``) and the owner rebuilds the list from the document.
    """
    page_moved = pyqtSignal(int, int)  # from_index, to_index

    BOX = QSize(120, 140)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pdf_handler = None
        self.setItemDelegate(ThumbnailDelegate(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self._render_next)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._timer.start())

    # ----------------------------------------------------------- drag & drop
    def dragEnterEvent(self, event):
        # external files are handled by the main window
        super().dragEnterEvent(event) if event.source() is self else event.ignore()

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event) if event.source() is self else event.ignore()

    def drop_target(self, from_index, pos):
        """Final page index for a page dropped at ``pos``."""
        item = self.itemAt(pos)
        if item is None:
            return self.count() - 1
        row = self.row(item)
        before = row if pos.y() < self.visualItemRect(item).center().y() else row + 1
        return before - 1 if before > from_index else before

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        try:
            from_index = self.currentRow()
            to_index = self.drop_target(from_index, event.position().toPoint())
        except Exception as e:
            logger.error(f"Thumbnail drop error: {e}")
            event.ignore()
            return
        # Tell Qt nothing was moved so it does not delete the dragged item.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if from_index >= 0 and from_index != to_index:
            # Defer: the list is rebuilt by the receiver, which must not happen
            # while Qt is still inside the drag-and-drop event loop.
            QTimer.singleShot(0, lambda f=from_index, t=to_index: self.page_moved.emit(f, t))

    # ------------------------------------------------------------- contents
    def clear_thumbnails(self):
        self.update_thumbnails(None)

    def update_thumbnails(self, pdf_handler):
        """Matches the list to the document; images are refreshed lazily."""
        self.pdf_handler = pdf_handler
        count = pdf_handler.page_count if pdf_handler and pdf_handler.doc else 0
        self.blockSignals(True)
        try:
            while self.count() > count:
                self.takeItem(self.count() - 1)
            while self.count() < count:
                self.addItem(QListWidgetItem())
            for i in range(count):
                self.item(i).setData(STALE_ROLE, True)
        finally:
            self.blockSignals(False)
        self._timer.start()

    def invalidate(self, page):
        item = self.item(page)
        if item:
            item.setData(STALE_ROLE, True)
            self._timer.start()

    def _render_next(self):
        """Renders one visible outdated page, then continues later."""
        handler = self.pdf_handler
        if not (handler and handler.doc and self.isVisible()):
            return
        view = self.viewport().rect().adjusted(0, -200, 0, 200)
        for i in range(min(self.count(), handler.page_count)):
            item = self.item(i)
            if not item.data(STALE_ROLE):
                continue
            rect = self.visualItemRect(item)
            if rect.top() > view.bottom():
                return
            if rect.intersects(view):
                item.setData(STALE_ROLE, False)
                page = handler.get_page(i)
                if page is not None and page.rect.width and page.rect.height:
                    scale = min(self.BOX.width() / page.rect.width, self.BOX.height() / page.rect.height)
                    item.setData(PIXMAP_ROLE, handler.get_page_pixmap(i, scale=scale, dpr=max(1.0, self.devicePixelRatioF())))
                self._timer.start()
                return

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._timer.start()

    def select_page(self, page_index: int):
        """Selects the thumbnail of ``page_index`` without emitting signals."""
        self.blockSignals(True)
        try:
            if 0 <= page_index < self.count():
                item = self.item(page_index)
                self.setCurrentItem(item)
                self.scrollToItem(item)
            else:
                self.clearSelection()
        finally:
            self.blockSignals(False)
