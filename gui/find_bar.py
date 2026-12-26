"""Search bar: looks through the document page by page without blocking."""
import logging

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QToolButton

from core import pdf_search
from gui import theme

logger = logging.getLogger("find_bar")


class FindBar(QFrame):
    hit_selected = pyqtSignal(int, int)        # page, number of the match on that page
    results_changed = pyqtSignal()             # marks of the visible page may differ
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("styleBar")
        self.setFixedHeight(44)
        self.pdf_handler = None
        self.hits: dict[int, list] = {}        # page -> matches (lists of rectangles)
        self.current: tuple[int, int] | None = None
        self._texts: dict[int, str] = {}       # folded page texts of this document state
        self._queue: list[int] = []
        self._start_page = 0
        self._jump = False

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 8, 0)
        self.input = QLineEdit(placeholderText="Belgede ara…")
        self.input.setClearButtonEnabled(True)
        self.input.setMaximumWidth(320)
        self.input.installEventFilter(self)
        self.count = QLabel()
        row.addWidget(self.input, 1)
        self.buttons = []
        for name, tip, slot in (("up", "Önceki (Shift+F3)", lambda: self.step(-1)),
                                ("down", "Sonraki (F3)", lambda: self.step(1))):
            b = QToolButton(toolTip=tip)
            theme.set_icon(b, name)
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons.append(b)
        row.addWidget(self.count)
        row.addStretch(1)
        close = QToolButton(toolTip="Kapat (Esc)")
        theme.set_icon(close, "close")
        close.clicked.connect(self.close_bar)
        row.addWidget(close)

        self._typing = QTimer(self, singleShot=True, interval=200)
        self._typing.timeout.connect(lambda: self.search(jump=True))
        self.input.textChanged.connect(lambda _: self._typing.start())
        self._worker = QTimer(self, interval=0)
        self._worker.timeout.connect(self._search_next_page)
        self._show_count()
        self.hide()

    # ------------------------------------------------------------------ control
    def open_bar(self, page, text=""):
        self._start_page = page
        self.show()
        if text:
            self.input.setText(text)
        self.input.setFocus()
        self.input.selectAll()
        if self.input.text() and not self.hits:
            self._typing.start()

    def close_bar(self):
        self._typing.stop()
        self._worker.stop()
        self.hits, self._queue, self.current = {}, [], None
        self.hide()
        self.results_changed.emit()
        self.closed.emit()

    def set_page(self, page):
        self._start_page = page

    def document_changed(self, handler):
        """Pages were added, removed, moved or another file was opened."""
        self.pdf_handler = handler
        self._texts.clear()
        if not self.isHidden():
            self.search(jump=False)
        else:
            self.hits, self.current = {}, None

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._typing.isActive():
                self._typing.stop()
                self.search(jump=True)
            else:
                self.step(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------- search
    def search(self, jump):
        """Restarts the search, beginning with the page being read."""
        self._worker.stop()
        self.hits, self.current, self._jump = {}, None, jump
        n = self.pdf_handler.page_count if self.pdf_handler and self.pdf_handler.doc else 0
        self._needle = pdf_search.fold(self.input.text())
        first = min(max(self._start_page, 0), max(n - 1, 0))
        self._queue = [*range(first, n), *range(first)] if self._needle else []
        self._show_count()
        self.results_changed.emit()
        if self._queue:
            self._worker.start()

    def _search_next_page(self):
        if not self._queue or not (self.pdf_handler and self.pdf_handler.doc):
            self._worker.stop()
            return
        page_no = self._queue.pop(0)
        try:
            page = self.pdf_handler.get_page(page_no)
            if page is not None:
                if page_no not in self._texts:
                    self._texts[page_no] = pdf_search.page_text(page)
                if self._needle in self._texts[page_no]:       # exact positions only where needed
                    found = pdf_search.find_on_page(page, self._needle)
                    if found:
                        self.hits[page_no] = found
                        self.results_changed.emit()
                        if self._jump:
                            self._jump = False
                            self._go(page_no, 0)
        except Exception as e:
            logger.warning(f"Search failed on page {page_no}: {e}")
        if not self._queue:
            self._worker.stop()
        self._show_count()

    def step(self, direction):
        """Next/previous match, continuing at the other end of the document."""
        order = [(p, i) for p in sorted(self.hits) for i in range(len(self.hits[p]))]
        if not order:
            return
        if self.current in order:
            target = order[(order.index(self.current) + direction) % len(order)]
        elif direction > 0:
            target = next((h for h in order if h[0] >= self._start_page), order[0])
        else:
            target = next((h for h in reversed(order) if h[0] <= self._start_page), order[-1])
        self._go(*target)

    def _go(self, page, index):
        self.current = (page, index)
        self._show_count()
        self.hit_selected.emit(page, index)

    def _show_count(self):
        total = sum(map(len, self.hits.values()))
        if not self.input.text().strip():
            text = ""
        elif not total:
            text = "Aranıyor…" if self._queue else "Sonuç yok"
        else:
            text = f"{total} sonuç"
            if self.current:
                before = sum(len(h) for p, h in self.hits.items() if p < self.current[0])
                text = f"{before + self.current[1] + 1} / {total}"
            if self._queue:
                text += "…"
        self.count.setText(text)
        for b in self.buttons:
            b.setEnabled(total > 0)
