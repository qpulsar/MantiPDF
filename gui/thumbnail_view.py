import logging

from PyQt6.QtWidgets import QListWidget, QListView, QListWidgetItem, QAbstractItemView, QApplication
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtCore import QSize, Qt, pyqtSignal, QTimer

logger = logging.getLogger("thumbnail_view")


class ThumbnailView(QListWidget):
    """Displays thumbnails of PDF pages and supports drag-and-drop reordering.

    The view never moves items itself on drop: it only reports the requested
    move (``page_moved``) and the owner rebuilds the list from the document.
    Letting QListWidget move/remove items while the owner simultaneously
    rebuilt the list was a source of crashes.
    """
    page_moved = pyqtSignal(int, int)  # from_index, to_index

    THUMB_SCALE = 0.2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setIconSize(QSize(100, 150))
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(10)
        self.setMovement(QListView.Movement.Snap)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setUniformItemSizes(True)

    # ----------------------------------------------------------- drag & drop
    def dragEnterEvent(self, event):
        if event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()  # external files are handled by the main window

    def dragMoveEvent(self, event):
        if event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        try:
            from_index = self.currentRow()
            target = self.itemAt(event.position().toPoint())
            to_index = self.row(target) if target is not None else self.count() - 1
        except Exception as e:
            logger.error(f"Thumbnail drop error: {e}")
            event.ignore()
            return

        # Tell Qt nothing was moved so it does not delete the dragged item.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

        if from_index >= 0 and to_index >= 0 and from_index != to_index:
            # Defer: the list is rebuilt by the receiver, which must not happen
            # while Qt is still inside the drag-and-drop event loop.
            QTimer.singleShot(0, lambda f=from_index, t=to_index: self.page_moved.emit(f, t))

    # ------------------------------------------------------------- contents
    def add_thumbnail(self, pixmap: QPixmap, page_num: int):
        item = QListWidgetItem(QIcon(pixmap) if pixmap and not pixmap.isNull() else QIcon(),
                               f"Page {page_num + 1}")
        item.setData(Qt.ItemDataRole.UserRole, page_num)
        item.setSizeHint(QSize(self.iconSize().width() + 10, self.iconSize().height() + 25))
        self.addItem(item)

    def clear_thumbnails(self):
        self.blockSignals(True)
        try:
            self.clear()
        finally:
            self.blockSignals(False)

    def update_thumbnails(self, pdf_handler):
        """Rebuilds all thumbnails from the current document."""
        self.blockSignals(True)
        self.setUpdatesEnabled(False)
        try:
            self.clear()
            if pdf_handler and pdf_handler.doc:
                count = pdf_handler.page_count
                dpr = max(1.0, float(self.devicePixelRatioF()))
                for page_num in range(count):
                    pixmap = pdf_handler.get_page_pixmap(page_num, scale=self.THUMB_SCALE, dpr=dpr)
                    # Always add an item (even if rendering failed) so that row
                    # numbers stay identical to page numbers.
                    self.add_thumbnail(pixmap, page_num)
                    if page_num % 25 == 24:
                        # Keep the UI responsive for large documents
                        QApplication.processEvents()
        finally:
            self.setUpdatesEnabled(True)
            self.blockSignals(False)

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
