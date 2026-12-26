"""Contextual bar above the page: shows the options of the active tool or the
selected object, and the actions for selected text."""
from datetime import date

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QColorDialog, QComboBox, QGridLayout, QHBoxLayout, QLabel, QMenu, QSpinBox,
                             QToolButton, QWidget, QWidgetAction, QFrame)

from core.pdf_annotations import KIND_LABELS
from gui import theme

SWATCHES = ["#000000", "#5F6673", "#FFFFFF", "#D92D20", "#F2790F", "#FFC800", "#FFEB3B",
            "#12A150", "#0F9B8E", "#2F6BDE", "#6941C6", "#DD2590", "#FFF6C2", "#DCE8FC"]
STAMPS = ["ONAYLANDI", "REDDEDİLDİ", "TASLAK", "GİZLİ", "İNCELENDİ", "ÖDENDİ", "KOPYA", "ACİL"]

AI_ITEMS = (("Açıkla", "açıkla"), ("Özetle", "özetle"), ("Türkçeye çevir", "çevir"), (None, None),
            ("Akademik dille yeniden yaz", "akademik"), ("Sadeleştir", "sadeleştir"),
            ("Profesyonel tonla yeniden yaz", "profesyonel"))

# Which controls make sense for which kind of object
FIELDS = {
    "rect": ("stroke", "fill", "width", "opacity"), "ellipse": ("stroke", "fill", "width", "opacity"),
    "polygon": ("stroke", "fill", "width", "opacity"),
    "line": ("stroke", "width", "arrow", "opacity"), "polyline": ("stroke", "width", "arrow", "opacity"),
    "ink": ("stroke", "width", "opacity"),
    "text": ("stroke", "fill", "font", "size", "bold", "align", "opacity"),
    "stamp": ("stamp", "stroke", "size", "opacity"), "note": ("stroke",),
    "highlight": ("stroke", "opacity"), "underline": ("stroke", "opacity"),
    "strikeout": ("stroke", "opacity"), "squiggly": ("stroke", "opacity"),
}


def rgb_to_qcolor(rgb):
    return QColor.fromRgbF(*rgb) if rgb else None


class ColorButton(QToolButton):
    """Shows a colour; click opens a palette."""
    picked = pyqtSignal(object)          # (r, g, b) floats or None

    def __init__(self, allow_none=False, parent=None):
        super().__init__(parent)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setIconSize(QSize(22, 22))
        self._rgb = None
        menu = QMenu(self)
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(8, 8, 8, 4)
        grid.setSpacing(2)
        for i, name in enumerate(SWATCHES):
            b = QToolButton()
            b.setIconSize(QSize(22, 22))
            b.setIcon(self._swatch(QColor(name)))
            b.setToolTip(name)
            b.clicked.connect(lambda _, n=name: (menu.close(), self._pick(QColor(n))))
            grid.addWidget(b, i // 7, i % 7)
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(box)
        menu.addAction(holder)
        if allow_none:
            menu.addAction("Dolgu yok", lambda: self._pick(None))
        menu.addAction("Başka renk…", self._custom)
        self.setMenu(menu)

    @staticmethod
    def _swatch(color):
        pix = QPixmap(44, 44)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(128, 128, 128, 160), 2))
        p.setBrush(color if color else QColor(255, 255, 255))
        p.drawEllipse(4, 4, 36, 36)
        if not color:
            p.setPen(QPen(QColor("#D92D20"), 4))
            p.drawLine(11, 33, 33, 11)
        p.end()
        pix.setDevicePixelRatio(2)
        return QIcon(pix)

    def set_rgb(self, rgb):
        self._rgb = rgb
        self.setIcon(self._swatch(rgb_to_qcolor(rgb)))

    def _pick(self, color):
        self.set_rgb((color.redF(), color.greenF(), color.blueF()) if color else None)
        self.picked.emit(self._rgb)

    def _custom(self):
        color = QColorDialog.getColor(rgb_to_qcolor(self._rgb) or QColor("black"), self.window(), "Renk Seç")
        if color.isValid():
            self._pick(color)


class StyleBar(QFrame):
    style_changed = pyqtSignal(dict)        # only the changed keys
    text_action = pyqtSignal(str)           # action on the selected page text

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("styleBar")
        self.setFixedHeight(44)             # constant: the page must not jump
        self._loading = False
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(6)
        self.title = QLabel(objectName="title")
        self.hint = QLabel()
        row.addWidget(self.title)
        row.addWidget(self.hint)
        self.controls = {}

        def field(key, label, *widgets):
            box = QWidget()
            lay = QHBoxLayout(box)
            lay.setContentsMargins(6, 0, 0, 0)
            lay.setSpacing(4)
            caption = QLabel(label) if label else None
            if caption:
                lay.addWidget(caption)
            for w in widgets:
                lay.addWidget(w)
            row.addWidget(box)
            self.controls[key] = (box, caption)

        self.stamp = QComboBox()
        self.stamp.setEditable(True)
        self.stamp.addItems(STAMPS)
        self.stamp.addItem(f"ONAYLANDI {date.today():%d.%m.%Y}")
        self.stamp.setMinimumWidth(170)
        self.stamp.setToolTip("Hazır bir damga seçin veya kendi metninizi yazın")
        self.stamp.currentTextChanged.connect(lambda t: t.strip() and self._emit(text=t.strip()))
        field("stamp", "Damga", self.stamp)

        self.stroke = ColorButton()
        self.stroke.picked.connect(lambda c: self._emit(stroke=c))
        field("stroke", "Renk", self.stroke)
        self.fill = ColorButton(allow_none=True)
        self.fill.picked.connect(lambda c: self._emit(fill=c))
        field("fill", "Dolgu", self.fill)

        self.width_box = self._spin(1, 30, " pt", "width")
        field("width", "Kalınlık", self.width_box)

        self.arrow = QComboBox()
        for text, value in (("Yok", "none"), ("Sonda", "end"), ("Başta", "start"), ("İki uçta", "both")):
            self.arrow.addItem(text, value)
        self.arrow.currentIndexChanged.connect(lambda _: self._emit(arrow=self.arrow.currentData()))
        field("arrow", "Ok ucu", self.arrow)

        self.font_box = QComboBox()
        for text, value in (("Düz (Sans)", "sans"), ("Tırnaklı (Serif)", "serif"), ("Eş aralıklı", "mono")):
            self.font_box.addItem(text, value)
        self.font_box.currentIndexChanged.connect(lambda _: self._emit(font=self.font_box.currentData()))
        field("font", "Yazı tipi", self.font_box)
        self.size_box = self._spin(4, 200, " pt", "size")
        field("size", "Boyut", self.size_box)

        self.bold = QToolButton(checkable=True, toolTip="Kalın")
        theme.set_icon(self.bold, "bold")
        self.bold.clicked.connect(lambda on: self._emit(bold=on))
        field("bold", "", self.bold)

        self.align_buttons = []
        for i, (name, tip) in enumerate((("align-left", "Sola hizala"), ("align-center", "Ortala"),
                                         ("align-right", "Sağa hizala"))):
            b = QToolButton(checkable=True, toolTip=tip)
            theme.set_icon(b, name)
            b.clicked.connect(lambda _, n=i: (self._show_align(n), self._emit(align=n)))
            self.align_buttons.append(b)
        field("align", "", *self.align_buttons)

        self.opacity = self._spin(10, 100, " %", None)
        self.opacity.setSingleStep(10)
        self.opacity.valueChanged.connect(lambda v: self._emit(opacity=v / 100))
        field("opacity", "Opaklık", self.opacity)

        # --- actions for selected page text
        copy = self._text_button("Kopyala", "copy", "copy")
        mark = self._text_button("Vurgula", "highlight", "highlight")
        under = self._text_button("Altını çiz", "underline", "underline")
        strike = self._text_button("Üstünü çiz", "strikeout", "strikeout")
        ai = QToolButton(text="Yapay zekâ", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup,
                         toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        theme.set_icon(ai, "ai")
        ai.setMenu(build_ai_menu(self, self.text_action.emit))
        field("textsel", "", copy, mark, under, strike, ai)
        row.addStretch(1)
        self.show_idle()

    # ------------------------------------------------------------- building
    def _spin(self, low, high, suffix, key):
        s = QSpinBox()
        s.setRange(low, high)
        s.setSuffix(suffix)
        s.setMinimumWidth(76)
        s.setKeyboardTracking(False)
        if key:
            s.valueChanged.connect(lambda v: self._emit(**{key: v}))
        return s

    def _text_button(self, text, icon, action):
        b = QToolButton(text=text, toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        theme.set_icon(b, icon)
        b.clicked.connect(lambda: self.text_action.emit(action))
        return b

    def _emit(self, **changes):
        if not self._loading:
            self.style_changed.emit(changes)

    def _show_align(self, n):
        for i, b in enumerate(self.align_buttons):
            b.setChecked(i == n)

    # -------------------------------------------------------------- content
    def _show_fields(self, keys):
        for key, (box, _) in self.controls.items():
            box.setVisible(key in keys)

    def show_idle(self, hint="Bir nesneyi seçmek için tıklayın, metin seçmek için sürükleyin."):
        self.title.hide()
        self.hint.setText(hint)
        self.hint.show()
        self._show_fields(())

    def show_text_selection(self):
        self.title.hide()
        self.hint.hide()
        self._show_fields(("textsel",))

    def show_style(self, kind, style):
        """Loads ``style`` (tool defaults or a selected object)."""
        fields = FIELDS.get(kind)
        self.title.setText(KIND_LABELS.get(kind, "Nesne"))
        self.title.show()
        if not fields:
            self.hint.setText("Taşımak için sürükleyin, silmek için Delete tuşuna basın.")
            self.hint.show()
            self._show_fields(())
            return
        self._loading = True
        try:
            self.controls["stroke"][1].setText("Yazı rengi" if kind == "text" else "Renk")
            self.controls["fill"][1].setText("Arka plan" if kind == "text" else "Dolgu")
            self.stroke.set_rgb(style.get("stroke") or (0, 0, 0))
            self.fill.set_rgb(style.get("fill"))
            self.width_box.setValue(round(style.get("width") or 1))
            self.opacity.setValue(round((style.get("opacity") or 1) * 100))
            self.arrow.setCurrentIndex(max(0, self.arrow.findData(style.get("arrow", "none"))))
            self.font_box.setCurrentIndex(max(0, self.font_box.findData(style.get("font", "sans"))))
            self.size_box.setValue(round(style.get("size") or 12))
            self.bold.setChecked(bool(style.get("bold")))
            self._show_align(style.get("align", 0))
            if kind == "stamp":
                self.stamp.setCurrentText(style.get("text") or STAMPS[0])
        finally:
            self._loading = False
        self.hint.hide()
        self._show_fields(fields)


def build_ai_menu(parent, callback):
    menu = QMenu("Yapay zekâ", parent)
    for text, key in AI_ITEMS:
        if text is None:
            menu.addSeparator()
        else:
            menu.addAction(text, lambda k=key: callback(k))
    return menu

