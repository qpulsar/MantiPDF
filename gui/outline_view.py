"""Table of contents (PDF bookmarks)."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QStackedLayout, QTreeWidget, QTreeWidgetItem, QWidget

PAGE_ROLE = Qt.ItemDataRole.UserRole


class OutlineView(QWidget):
    page_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._toc = None
        self.layers = QStackedLayout(self)
        self.empty = QLabel("Bu belgede içindekiler bilgisi yok.", objectName="muted")
        self.empty.setWordWrap(True)
        self.empty.setMargin(16)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.itemClicked.connect(self._open)
        self.tree.itemActivated.connect(self._open)
        self.layers.addWidget(self.empty)
        self.layers.addWidget(self.tree)

    def _open(self, item, _column=0):
        page = item.data(0, PAGE_ROLE)
        if page >= 0:
            self.page_requested.emit(page)

    def set_toc(self, toc):
        """``toc``: [level, title, page (1-based, -1 = target was deleted)]."""
        if toc == self._toc:
            return
        self._toc = toc
        self.tree.clear()
        parents = []                           # last item of every open level
        for level, title, page in toc:
            item = QTreeWidgetItem([" ".join(title.split()) or "—"])
            item.setData(0, PAGE_ROLE, page - 1 if page > 0 else -1)
            item.setToolTip(0, f"{title}\nSayfa {page}" if page > 0 else f"{title}\n(Sayfası silinmiş)")
            if page <= 0:
                item.setDisabled(True)
            del parents[max(0, level - 1):]
            if parents:
                parents[-1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            parents.append(item)
        if len(toc) <= 60:
            self.tree.expandAll()
        self.layers.setCurrentWidget(self.tree if toc else self.empty)

    def _items(self, parent=None):
        parent = parent or self.tree.invisibleRootItem()
        for i in range(parent.childCount()):
            yield parent.child(i)
            yield from self._items(parent.child(i))

    def show_page(self, page):
        """Marks the section that contains the page being read."""
        best = None
        for item in self._items():
            p = item.data(0, PAGE_ROLE)
            if 0 <= p <= page and (best is None or p > best.data(0, PAGE_ROLE)):
                best = item
        self.tree.setCurrentItem(best)
