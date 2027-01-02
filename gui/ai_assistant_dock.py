from PyQt6.QtCore import Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget

from core.structuring_handler import StructuringHandler
from gui import theme


class AIChatBubble(QFrame):
    """A single message bubble in the chat UI."""
    def __init__(self, text, sender="user", parent=None):
        super().__init__(parent)
        user = sender == "user"
        self.setObjectName("bubbleUser" if user else "bubbleAi")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        self.text_label = QLabel()
        self.text_label.setTextFormat(Qt.TextFormat.PlainText if user else Qt.TextFormat.MarkdownText)
        self.text_label.setText(text)
        self.text_label.setWordWrap(True)
        self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.text_label)


class AIAssistantDock(QWidget):
    """Dockable widget for AI interactions (Chat, Summarize, etc.)."""
    
    send_query = pyqtSignal(str) # Emitted when user sends a chat message
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.ai_handler = main_window.ai_handler
        self.struct_handler = StructuringHandler(self.ai_handler)
        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame(objectName="panelHeader")
        header.setFixedHeight(44)
        head = QHBoxLayout(header)
        head.setContentsMargins(14, 0, 8, 0)
        head.addWidget(QLabel("Yapay zekâ"))
        head.addStretch(1)
        layout.addWidget(header)

        # --- Quick actions ---
        actions = QHBoxLayout()
        actions.setContentsMargins(12, 10, 12, 4)
        actions.setSpacing(6)
        self.summarize_btn = QPushButton("Özetle", toolTip="Belgeyi özetle")
        self.keywords_btn = QPushButton("Kavramlar", toolTip="Anahtar kavramları çıkar")
        self.timeline_btn = QPushButton("Zaman çizelgesi", toolTip="Belgedeki olayları tarih sırasıyla listele")
        for b in (self.summarize_btn, self.keywords_btn, self.timeline_btn):
            b.setStyleSheet("padding: 5px 9px;")
            actions.addWidget(b)
        actions.addStretch(1)
        layout.addLayout(actions)

        # --- Chat ---
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_container = QWidget(objectName="panel")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(12, 8, 12, 8)
        self.chat_layout.setSpacing(8)
        self.chat_layout.addStretch()
        self.scroll_area.setWidget(self.chat_container)
        layout.addWidget(self.scroll_area, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(2)
        layout.addWidget(self.progress_bar)

        note = QLabel("Belge metni yalnızca siz bir işlem başlattığınızda yapay zekâ sağlayıcınıza gönderilir. "
                      "Yanıt alınamazsa anahtarı kayıtlı diğer sağlayıcılar denenir. "
                      "Yerel model seçiliyse hiçbir şey gönderilmez.",
                      objectName="muted")
        note.setWordWrap(True)
        note.setContentsMargins(14, 6, 14, 8)
        layout.addWidget(note)

        # --- Input ---
        footer = QFrame(objectName="panelFooter")
        row = QHBoxLayout(footer)
        row.setContentsMargins(12, 10, 12, 10)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Belge hakkında soru sorun…")
        self.chat_input.setMinimumHeight(32)
        self.chat_input.returnPressed.connect(self.on_send_clicked)
        self.send_btn = QToolButton(toolTip="Gönder")
        self.send_btn.setProperty("primary", True)
        theme.set_icon(self.send_btn, "send")
        self.send_btn.clicked.connect(self.on_send_clicked)
        row.addWidget(self.chat_input)
        row.addWidget(self.send_btn)
        layout.addWidget(footer)

    def connect_signals(self):
        self.ai_handler.response_received.connect(self.on_ai_response)
        self.ai_handler.error_occurred.connect(self.on_ai_error)
        self.ai_handler.progress_updated.connect(self.on_progress)
        
        self.summarize_btn.clicked.connect(self.main_window.ai_summarize_doc)
        self.keywords_btn.clicked.connect(self.on_keywords_clicked)
        self.timeline_btn.clicked.connect(self.on_timeline_clicked)

    def on_progress(self, value, message):
        self.progress_bar.setVisible(True)
        if value < 100:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setVisible(False)
        self.main_window.status_bar.showMessage(message, 6000)

    def _has_doc(self):
        handler = self.main_window.pdf_handler
        if not handler.doc:
            self.add_message("Lütfen önce bir PDF belgesi açın.", "ai")
            return False
        return True

    def on_keywords_clicked(self):
        if not self._has_doc():
            return
        self.add_message("Belgedeki anahtar kavramlar çıkarılıyor...", "ai")
        text = self.main_window.pdf_handler.get_text_range(0, 10)[:20000]
        prompt = ("Lütfen bu belgedeki anahtar kavramları ve aralarındaki ilişkileri liste şeklinde çıkar."
                  f"\n\nBELGE:\n{text}")
        self._busy()
        self.ai_handler.generate_response_async(prompt, use_context=False)

    def on_timeline_clicked(self):
        if not self._has_doc():
            return
        self.add_message("Belgedeki kronolojik olaylar analiz ediliyor...", "ai")
        # Text is extracted on the GUI thread; the AI call runs in background
        text = self.main_window.pdf_handler.get_text_range(0, 10)[:20000]
        self._busy()

        def show(data):
            self.progress_bar.setVisible(False)
            if data and isinstance(data, list):
                formatted = "### Zaman Çizelgesi\n\n"
                for item in data:
                    if isinstance(item, dict):
                        formatted += f"- **{item.get('date', 'Belirsiz')}**: {item.get('event', '')}\n"
                self.add_message(formatted, "ai")
            else:
                self.add_message("Zaman çizelgesi oluşturulamadı.", "ai")

        self.ai_handler.run_async(self.struct_handler.generate_timeline_data, text, on_result=show)

    def _busy(self):
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)  # Indeterminate

    def on_send_clicked(self):
        text = self.chat_input.text().strip()
        if text:
            self.add_message(text, "user")
            self.chat_input.clear()
            self._busy()
            self.main_window.prepare_ai_question()
            self.ai_handler.generate_response_async(text)

    @pyqtSlot(str)
    def on_ai_response(self, response):
        self.progress_bar.setVisible(False)
        self.add_message(response, "ai")

    @pyqtSlot(str)
    def on_ai_error(self, error_msg):
        self.progress_bar.setVisible(False)
        self.add_message(f"Hata: {error_msg}", "ai")

    def add_message(self, text, sender):
        bubble = AIChatBubble(str(text), sender)
        # Add before the stretch
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)

        # Scroll to bottom once the layout has been updated
        bar = self.scroll_area.verticalScrollBar()
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))
