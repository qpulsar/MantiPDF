"""Application look: colour palettes, style sheet and line icons.

Everything is generated from code, so no per-theme image files are needed and
icons stay sharp on every display density.
"""
import os

from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt, QTemporaryDir
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

LIGHT = {
    "window": "#F4F5F7", "surface": "#FFFFFF", "canvas": "#DFE2E7", "border": "#D5D9E0",
    "text": "#1F2430", "muted": "#667085", "disabled": "#B4BAC5", "hover": "#E9ECF1",
    "accent": "#2F6BDE", "accent_soft": "#DCE8FC", "accent_text": "#FFFFFF", "danger": "#C93A3A",
}
DARK = {
    "window": "#212327", "surface": "#2B2E33", "canvas": "#17181B", "border": "#3D4148",
    "text": "#E3E6EB", "muted": "#9AA1AD", "disabled": "#5B616B", "hover": "#363A41",
    "accent": "#6EA0F7", "accent_soft": "#2C3F62", "accent_text": "#10151F", "danger": "#EF7676",
}

_current = LIGHT
_mode = "system"
_files = None        # QTemporaryDir with the arrow images used by the style sheet

# 24x24 outline icons: only the drawing, stroke settings are added on render.
ICONS = {
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M7 3v5h8V3M7 21v-7h10v7"/>',
    "print": '<path d="M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 14h12v7H6z"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
    "prev": '<path d="M15 18l-6-6 6-6"/>',
    "next": '<path d="M9 18l6-6-6-6"/>',
    "up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "zoom-in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M11 8v6M8 11h6"/>',
    "zoom-out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M8 11h6"/>',
    "fit-width": '<path d="M3 5v14M21 5v14M7 12h10M9.500 9L6.500 12l3 3M14.500 9l3 3-3 3"/>',
    "fit-page": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    "theme": '<circle cx="12" cy="12" r="9"/><path d="M12 3v18a9 9 0 0 0 0-18z" fill="COLOR"/>',
    "ai": '<path d="M11 4l1.800 5.200L18 11l-5.200 1.800L11 18l-1.800-5.200L4 11l5.200-1.800z"/><path d="M18.500 15.500l.8 2.200 2.200.8-2.200.8-.8 2.200-.8-2.200-2.200-.8 2.200-.8z"/>',
    "select": '<path d="M5 3l14 8-6 1.800L9.800 19z"/>',
    "note": '<path d="M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-8l-5 4v-4H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z"/><path d="M7.500 9h9M7.500 12.500h6"/>',
    "text": '<path d="M5 7V4h14v3M12 4v16M9 20h6"/>',
    "highlight": '<path d="M9 14l-2 5 5-2 8.500-8.500a2 2 0 0 0-3-3z"/><path d="M3 22h18"/>',
    "underline": '<path d="M7 4v7a5 5 0 0 0 10 0V4M5 21h14"/>',
    "strikeout": '<path d="M17 7c0-2-2-3.200-5-3.200S7 5.200 7 7.500c0 6 10.500 3 10.500 8.500 0 2.500-2.200 4.200-5.500 4.200S6.500 18.500 6.500 16M3 12h18"/>',
    "ink": '<path d="M3 17c3-9 6-12 8-10s-4 9-1.500 10.500S15 9 17.500 10.500 15 18 21 16"/>',
    "line": '<path d="M5 19L19 5"/>',
    "arrow": '<path d="M5 19L19 5M10 5h9v9"/>',
    "rect": '<rect x="3.500" y="5.500" width="17" height="13" rx="1"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="9" ry="7"/>',
    "stamp": '<path d="M9 14c1-2 1-4 0-6a3.300 3.300 0 1 1 6 0c-1 2-1 4 0 6h3a2 2 0 0 1 2 2v2H4v-2a2 2 0 0 1 2-2zM4 21h16"/>',
    "page-add": '<path d="M13 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9zM13 3v6h6M12 12v6M9 15h6"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5.500M14 11v5.500"/>',
    "rotate-left": '<path d="M4 4v6h6"/><path d="M4.500 10a8 8 0 1 1-.4 4.500"/>',
    "rotate-right": '<path d="M20 4v6h-6"/><path d="M19.500 10a8 8 0 1 0 .4 4.500"/>',
    "merge": '<rect x="3" y="3" width="10" height="12" rx="1"/><path d="M17 9h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1v-1"/><path d="M8 6.500v5M5.500 9h5"/>',
    "split": '<path d="M12 3v18" stroke-dasharray="2.500 2.500"/><path d="M8 5H4a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h4M16 5h4a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-4"/>',
    "copy": '<rect x="8" y="8" width="13" height="13" rx="1.500"/><path d="M16 8V4.500A1.500 1.500 0 0 0 14.500 3h-10A1.500 1.500 0 0 0 3 4.500v10A1.500 1.500 0 0 0 4.500 16H8"/>',
    "edit": '<path d="M4 20l1-5L16 4l4 4L9 19z"/>',
    "front": '<rect x="3" y="3" width="11" height="11" rx="1" fill="COLOR"/><path d="M17.500 10H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1v-2.500"/>',
    "back": '<path d="M17.500 10H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1v-2.500" fill="COLOR"/><rect x="3" y="3" width="11" height="11" rx="1"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "send": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "bold": '<path d="M7 4h6a4 4 0 0 1 0 8H7zM7 12h7a4 4 0 0 1 0 8H7z"/>',
    "align-left": '<path d="M4 6h16M4 12h10M4 18h13"/>',
    "align-center": '<path d="M4 6h16M7 12h10M5.500 18h13"/>',
    "align-right": '<path d="M4 6h16M10 12h10M7 18h13"/>',
}


def colors() -> dict:
    return _current


def is_dark() -> bool:
    return _current is DARK


def mode() -> str:
    return _mode


def normalize_mode(value) -> str:
    """Maps saved settings (also of older versions) to light/dark/system."""
    value = str(value or "")
    if value in ("light", "dark", "system"):
        return value
    return "dark" if value.startswith("dark") else "light" if value.startswith("light") else "system"


def _pixmap(name, color, size, dpr):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.700" stroke-linecap="round" stroke-linejoin="round">'
           f'{ICONS[name].replace("COLOR", color)}</svg>')
    pix = QPixmap(QSize(int(size * dpr), int(size * dpr)))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def icon(name, color=None) -> QIcon:
    result = QIcon()
    c = _current
    for dpr in (1, 2, 3):
        result.addPixmap(_pixmap(name, color or c["text"], 20, dpr), QIcon.Mode.Normal, QIcon.State.Off)
        result.addPixmap(_pixmap(name, color or c["accent"], 20, dpr), QIcon.Mode.Normal, QIcon.State.On)
        result.addPixmap(_pixmap(name, c["disabled"], 20, dpr), QIcon.Mode.Disabled, QIcon.State.Off)
    return result


def set_icon(target, name):
    """Gives a button/action an icon that follows theme changes."""
    target.setProperty("iconName", name)
    target.setIcon(icon(name, _current["accent_text"] if target.property("primary") else None))


def refresh_icons(root):
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import QAbstractButton
    for cls in (QAction, QAbstractButton):
        for obj in root.findChildren(cls):
            name = obj.property("iconName")
            if name:
                set_icon(obj, name)


def apply(app: QApplication, new_mode: str):
    """Applies 'light', 'dark' or 'system' to the whole application."""
    global _current, _mode
    _mode = normalize_mode(new_mode)
    dark = _mode == "dark"
    if _mode == "system":
        dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    _current = DARK if dark else LIGHT
    c = _current
    if app.style().objectName().lower() != "fusion":
        app.setStyle("Fusion")
    pal = QPalette()
    R = QPalette.ColorRole
    for role, key in ((R.Window, "window"), (R.WindowText, "text"), (R.Base, "surface"),
                      (R.AlternateBase, "window"), (R.Text, "text"), (R.Button, "surface"),
                      (R.ButtonText, "text"), (R.ToolTipBase, "surface"), (R.ToolTipText, "text"),
                      (R.PlaceholderText, "muted"), (R.Highlight, "accent"), (R.HighlightedText, "accent_text"),
                      (R.Link, "accent"), (R.Mid, "border"), (R.Dark, "border"), (R.Light, "surface")):
        pal.setColor(role, QColor(c[key]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["disabled"]))
    app.setPalette(pal)
    app.setStyleSheet(_qss(c))


def _arrow(name, path, color):
    """Style sheets can only show images from files."""
    global _files
    if _files is None:
        _files = QTemporaryDir()
    target = os.path.join(_files.path(), f"{name}-{color[1:]}.svg")
    with open(target, "w", encoding="utf-8") as f:
        f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10" fill="none" '
                f'stroke="{color}" stroke-width="1.500" stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')
    return target.replace(os.sep, "/")


def _qss(c):
    down, up = _arrow("down", "M2 3.500L5 6.500L8 3.500", c["muted"]), _arrow("up", "M2 6.500L5 3.500L8 6.500", c["muted"])
    return f"""
QToolTip {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px 6px; }}
QMenuBar {{ background: {c['surface']}; border-bottom: 1px solid {c['border']}; }}
QMenuBar::item {{ padding: 5px 10px; background: transparent; }}
QMenuBar::item:selected {{ background: {c['hover']}; border-radius: 4px; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 26px 6px 10px; border-radius: 4px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}
QMenu::item:disabled {{ color: {c['disabled']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 4px 8px; }}

QToolBar {{ background: {c['surface']}; border: none; border-bottom: 1px solid {c['border']}; padding: 5px 8px; spacing: 2px; }}
QToolBar::separator {{ background: {c['border']}; width: 1px; margin: 5px 6px; }}
QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 6px; }}
QToolButton:hover {{ background: {c['hover']}; }}
QToolButton:pressed, QToolButton:checked {{ background: {c['accent_soft']}; }}
QToolButton:focus {{ outline: none; }}
QToolButton::menu-indicator {{ image: none; }}

#toolRail {{ background: {c['surface']}; border-right: 1px solid {c['border']}; }}
#styleBar {{ background: {c['surface']}; border-bottom: 1px solid {c['border']}; }}
#styleBar QLabel, #muted {{ color: {c['muted']}; }}
#styleBar #title {{ color: {c['text']}; font-weight: 600; }}
#canvasArea {{ background: {c['canvas']}; border: none; }}
#pageCanvas {{ background: {c['canvas']}; }}
#railLine {{ background: {c['border']}; }}

QDockWidget {{ titlebar-close-icon: none; titlebar-normal-icon: none; }}
#panel {{ background: {c['window']}; }}
#panelHeader {{ background: {c['window']}; border-bottom: 1px solid {c['border']}; }}
#panelHeader QLabel {{ font-weight: 600; }}
#panelFooter {{ background: {c['window']}; border-top: 1px solid {c['border']}; }}
QMainWindow::separator {{ background: {c['border']}; width: 1px; height: 1px; }}
QStatusBar {{ background: {c['surface']}; border-top: 1px solid {c['border']}; color: {c['muted']}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c['muted']}; padding: 0 8px; }}

QPushButton {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:focus {{ border-color: {c['accent']}; }}
QPushButton:disabled {{ color: {c['disabled']}; }}
QPushButton:default, QPushButton[primary="true"] {{ background: {c['accent']}; color: {c['accent_text']}; border-color: {c['accent']}; }}
QPushButton:default:disabled {{ background: {c['border']}; border-color: {c['border']}; color: {c['muted']}; }}
QToolButton[primary="true"] {{ background: {c['accent']}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 4px 8px;
    selection-background-color: {c['accent']}; selection-color: {c['accent_text']}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {c['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QSpinBox::up-button, QSpinBox::down-button {{ background: transparent; border: none; width: 18px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {c['hover']}; }}
QSpinBox::up-button {{ subcontrol-position: top right; margin: 1px 1px 0 0; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; margin: 0 1px 1px 0; }}
QSpinBox::up-arrow {{ image: url("{up}"); width: 9px; height: 9px; }}
QSpinBox::down-arrow {{ image: url("{down}"); width: 9px; height: 9px; }}
QComboBox QAbstractItemView {{ background: {c['surface']}; border: 1px solid {c['border']};
    selection-background-color: {c['accent_soft']}; selection-color: {c['text']}; outline: none; }}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 8px; margin-top: 10px; padding: 12px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {c['muted']}; }}
QListWidget {{ background: {c['window']}; border: none; outline: none; }}
QTreeWidget {{ background: {c['window']}; border: none; outline: none; padding: 6px 4px; }}
QTreeWidget::item {{ padding: 5px 4px; }}
QTreeWidget::item:hover {{ background: {c['hover']}; }}
QTreeWidget::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}
#panelTab {{ padding: 5px 8px; color: {c['muted']}; }}
#panelTab:checked {{ color: {c['text']}; background: {c['accent_soft']}; }}
QDialog QListWidget {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 6px; }}
QDialog QListWidget::item {{ padding: 5px; }}
QDialog QListWidget::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{ padding: 7px 14px; color: {c['muted']}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom-color: {c['accent']}; }}
QProgressBar {{ background: {c['border']}; border: none; }}
QProgressBar::chunk {{ background: {c['accent']}; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {c['disabled']}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {c['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}

#startPage {{ background: {c['canvas']}; }}
#startCard {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
#startTitle {{ font-size: 24px; font-weight: 600; }}
#recentItem {{ text-align: left; border: none; background: transparent; padding: 7px 8px; }}
#recentItem:hover {{ background: {c['hover']}; }}
#dropOverlay {{ background: {c['accent_soft']}; color: {c['text']}; font-size: 18px; border: 2px dashed {c['accent']}; }}
#bubbleUser {{ background: {c['accent_soft']}; border-radius: 10px; }}
#bubbleAi {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}
"""
