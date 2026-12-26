"""Shown while no document is open."""
import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget


class StartPage(QWidget):
    open_clicked = pyqtSignal()
    file_clicked = pyqtSignal(str)

    def __init__(self):
        super().__init__(objectName="startPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer = QVBoxLayout(self)
        card = QFrame(objectName="startCard")
        card.setFixedWidth(460)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 28, 32, 24)
        lay.setSpacing(8)
        lay.addWidget(QLabel("MantıPDF", objectName="startTitle"))
        hint = QLabel("Bir PDF açın ya da dosyayı bu pencereye sürükleyin.", objectName="muted")
        lay.addWidget(hint)
        button = QPushButton("PDF aç…")
        button.setProperty("primary", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self.open_clicked)
        lay.addSpacing(8)
        lay.addWidget(button)
        self.recent_title = QLabel("Son açılanlar", objectName="muted")
        lay.addSpacing(12)
        lay.addWidget(self.recent_title)
        self.recent_layout = QVBoxLayout()
        self.recent_layout.setSpacing(0)
        lay.addLayout(self.recent_layout)

    def set_recent(self, files):
        while self.recent_layout.count():
            self.recent_layout.takeAt(0).widget().deleteLater()
        for path in files[:6]:
            b = QPushButton(objectName="recentItem")
            text = b.fontMetrics().elidedText(os.path.basename(path), Qt.TextElideMode.ElideMiddle, 370)
            b.setText(text.replace("&", "&&"))
            b.setToolTip(path)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _, p=path: self.file_clicked.emit(p))
            self.recent_layout.addWidget(b)
        self.recent_title.setVisible(bool(files))
