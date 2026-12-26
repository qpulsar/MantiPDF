import copy
import json
import logging
import os

from PyQt6.QtCore import QRect, QSettings, QSize, QStandardPaths, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QKeySequence, QPageLayout, QPainter
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
                             QLabel, QLineEdit, QMainWindow, QMessageBox, QSizePolicy, QSpinBox,
                             QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from core.ai_handler import AIHandler
from core.form_handler import FormHandler
from core.pdf_handler import PDFHandler
from core.professional_handler import ProfessionalHandler
from gui import theme
from gui.about_dialog import AboutDialog
from gui.ai_assistant_dock import AIAssistantDock
from gui.ai_settings_dialog import AISettingsDialog
from gui.find_bar import FindBar
from gui.outline_view import OutlineView
from gui.pdf_viewer import DEFAULT_STYLES, PDFViewer, kind_of_tool
from gui.start_page import StartPage
from gui.style_bar import StyleBar
from gui.thumbnail_view import ThumbnailView

logger = logging.getLogger("main_window")

PDF_FILTER = "PDF Dosyaları (*.pdf);;Tüm Dosyalar (*)"
STATE_VERSION = 2          # layout of docks/toolbars; older saved states are ignored
MAX_RECENT = 8

# id, title, shortcut, hint; None = separator
TOOLS = [
    ("select", "Seç", "V", "Nesneyi seçmek için tıklayın, metin seçmek için sürükleyin."),
    None,
    ("highlight", "Vurgula", "H", "Vurgulanacak metnin üzerinde sürükleyin."),
    ("underline", "Altını çiz", "U", "Altı çizilecek metnin üzerinde sürükleyin."),
    ("strikeout", "Üstünü çiz", "K", "Üstü çizilecek metnin üzerinde sürükleyin."),
    None,
    ("note", "Not", "N", "Not eklemek istediğiniz yere tıklayın."),
    ("text", "Metin kutusu", "T", "Yazmaya başlamak için tıklayın veya bir alan çizin."),
    None,
    ("ink", "Serbest çizim", "P", "Çizmek için basılı tutup sürükleyin."),
    ("line", "Çizgi", "L", "Sürükleyin. Shift: 45° açılara kilitler."),
    ("arrow", "Ok", "A", "Sürükleyin. Shift: 45° açılara kilitler."),
    ("rect", "Dikdörtgen", "R", "Sürükleyin. Shift: kare çizer."),
    ("ellipse", "Elips", "E", "Sürükleyin. Shift: daire çizer."),
    ("stamp", "Damga", "S", "Damgayı yerleştirmek için tıklayın."),
]


class BusyCursor:
    """Context manager that shows a wait cursor during long operations."""
    def __enter__(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        return self

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()
        return False


class MainWindow(QMainWindow):
    """Main application window for MantiPDF Editor."""

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("MantıPDF")
        self.setMinimumSize(860, 560)
        self.resize(1280, 840)
        self.setUnifiedTitleAndToolBarOnMac(False)
        self.settings = QSettings("MantiPDF", "Editor")

        self.pdf_handler = PDFHandler()
        self.current_page_index = 0
        self.ai_handler = AIHandler()
        self.prof_handler = ProfessionalHandler(self.ai_handler)
        self.form_handler = FormHandler(self.ai_handler)

        self.pdf_viewer = PDFViewer(self)
        self.style_bar = StyleBar(self)
        self.find_bar = FindBar(self)
        self.act: dict[str, QAction] = {}
        self._create_actions()
        self._build_central()
        self._build_docks()
        self._build_menus()
        self._build_toolbar()
        self._build_status_bar()
        self._connect()
        self._restore_settings()
        self.setAcceptDrops(True)
        self.refresh_document_views(-1)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _action(self, key, text, slot, shortcut=None, icon=None, needs_doc=True, checkable=False, tip=None):
        a = QAction(text, self)
        a.setMenuRole(QAction.MenuRole.NoRole)       # no guessing from the text on macOS
        a.setCheckable(checkable)
        if shortcut:
            shortcuts = shortcut if isinstance(shortcut, (list, tuple)) else [shortcut]
            a.setShortcuts([QKeySequence(s) for s in shortcuts])
            native = a.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            a.setToolTip(f"{tip or text.rstrip('….')}  ({native})")
        else:
            a.setToolTip(tip or text.rstrip("…."))
        if icon:
            theme.set_icon(a, icon)
            a.setIconVisibleInMenu(False)

        def run(*_):
            # A text being typed or a pending change is written first, so no
            # command ever works on an outdated document.
            self.pdf_viewer.flush()
            slot()
        a.triggered.connect(run)
        a.setProperty("needsDoc", needs_doc)
        self.act[key] = a
        self.addAction(a)
        return a

    def _create_actions(self):
        A, K = self._action, QKeySequence.StandardKey
        v = self.pdf_viewer
        A("open", "Aç…", self.open_pdf, "Ctrl+O", "open", needs_doc=False)
        A("save", "Kaydet", self.save_pdf, "Ctrl+S", "save")
        A("save_as", "Farklı kaydet…", self.save_pdf_as, "Ctrl+Shift+S")
        A("print", "Yazdır…", self.print_pdf, "Ctrl+P", "print")
        A("close", "Belgeyi kapat", self.close_pdf, "Ctrl+W")
        A("quit", "Çıkış", self.close, "Ctrl+Q", needs_doc=False).setMenuRole(QAction.MenuRole.QuitRole)

        A("undo", "Geri al", self.undo, "Ctrl+Z", "undo")
        A("redo", "Yinele", self.redo, ["Ctrl+Shift+Z", "Ctrl+Y"], "redo")
        A("copy", "Kopyala", v.copy, QKeySequence(K.Copy))
        A("paste", "Nesneyi yapıştır", v.paste, QKeySequence(K.Paste))
        A("duplicate", "Çoğalt", v.duplicate, "Ctrl+D")
        A("delete", "Nesneyi sil", v.delete_selected, ["Delete", "Backspace"], "trash")
        A("front", "Öne getir", lambda: v.restack_selected(True), "Ctrl+Shift+]", "front")
        A("back", "Arkaya gönder", lambda: v.restack_selected(False), "Ctrl+Shift+[", "back")
        # Escape must not write the text being typed: not wrapped by flush()
        esc = QAction("Vazgeç", self)
        esc.setShortcut("Esc")
        esc.triggered.connect(self._escape)
        self.addAction(esc)

        A("find", "Bul…", self.open_find, "Ctrl+F", "search", tip="Belgede ara")
        A("find_next", "Sonrakini bul", lambda: self._find_step(1), "F3")
        A("find_prev", "Öncekini bul", lambda: self._find_step(-1), "Shift+F3")

        A("zoom_in", "Yakınlaştır", v.zoom_in, ["Ctrl++", "Ctrl+="], "zoom-in")
        A("zoom_out", "Uzaklaştır", v.zoom_out, "Ctrl+-", "zoom-out")
        A("zoom_100", "Gerçek boyut", lambda: v.set_scale(1.0), "Ctrl+1")
        A("fit_width", "Genişliğe sığdır", lambda: v.set_fit("width"), "Ctrl+2", "fit-width", checkable=True)
        A("fit_page", "Sayfayı sığdır", lambda: v.set_fit("page"), "Ctrl+0", "fit-page", checkable=True)

        A("first", "İlk sayfa", self.first_page, "Home")
        A("prev", "Önceki sayfa", self.previous_page, "PgUp", "prev")
        A("next", "Sonraki sayfa", self.next_page, "PgDown", "next")
        A("last", "Son sayfa", self.last_page, "End")
        A("goto", "Sayfaya git…", self._focus_page_box, "Ctrl+G")
        A("rot_left", "Sola döndür", self.rotate_left, "Ctrl+Shift+L", "rotate-left")
        A("rot_right", "Sağa döndür", self.rotate_right, "Ctrl+Shift+R", "rotate-right")
        A("rot_180", "180° döndür", self.rotate_180)
        A("page_add", "Boş sayfa ekle", self.add_page, "Ctrl+Shift+N", "page-add")
        A("page_del", "Sayfayı sil", self.delete_page, "Ctrl+Shift+D", "trash")
        A("page_top", "En başa taşı", lambda: self.move_selected_page("top"))
        A("page_up", "Yukarı taşı", lambda: self.move_selected_page("up"), "Ctrl+Shift+Up", "up")
        A("page_down", "Aşağı taşı", lambda: self.move_selected_page("down"), "Ctrl+Shift+Down", "down")
        A("page_bottom", "En sona taşı", lambda: self.move_selected_page("bottom"))

        A("merge", "PDF ekle (birleştir)…", self.merge_pdf, icon="merge")
        A("merge_folder", "Klasördeki PDF'leri birleştir…", self.merge_pdfs_in_folder, needs_doc=False)
        A("split", "PDF'i böl…", self.split_pdf, icon="split")

        A("ai_panel", "Yapay zekâ paneli", self.toggle_ai_assistant, "Ctrl+Shift+A", "ai", needs_doc=False, checkable=True)
        A("ai_summary", "Belgeyi özetle", self.ai_summarize_doc)
        A("ai_contract", "Sözleşme analizi", self.ai_analyze_contract)
        A("ai_invoice", "Fatura verisi çıkar", self.ai_extract_invoice)
        A("ai_form", "Form doldurma önerileri", self.ai_form_assistant)
        A("ai_diff", "Başka bir belgeyle karşılaştır…", self.ai_compare_docs)
        A("ai_read", "Okunabilirlik analizi", self.ai_analyze_readability)
        A("ai_settings", "Yapay zekâ ayarları…", self.show_ai_settings, needs_doc=False)
        A("about", "MantıPDF hakkında", self.show_about_dialog, needs_doc=False).setMenuRole(QAction.MenuRole.AboutRole)

        self.tool_group = QActionGroup(self)
        self.hints = {}
        for item in TOOLS:
            if item:
                name, title, key, hint = item
                self.hints[name] = hint
                a = A(f"tool_{name}", title, lambda n=name: self.pdf_viewer.set_tool(n), key, name, checkable=True)
                self.tool_group.addAction(a)
        self.act["tool_select"].setChecked(True)
        keep = QAction("Çizimden sonra aracı açık tut", self, checkable=True)
        keep.toggled.connect(lambda on: setattr(self.pdf_viewer, "keep_tool", on))
        self.act["keep_tool"] = keep

    def _button(self, key, tooltip_only=True):
        b = QToolButton()
        b.setDefaultAction(self.act[key])
        b.setIconSize(QSize(20, 20))
        b.setAutoRaise(True)
        if not tooltip_only:
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        return b

    def _build_central(self):
        self.stack = QStackedWidget()
        self.start_page = StartPage()
        self.stack.addWidget(self.start_page)

        editor = QWidget()
        outer = QHBoxLayout(editor)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        rail = QFrame(objectName="toolRail")
        col = QVBoxLayout(rail)
        col.setContentsMargins(6, 8, 6, 8)
        col.setSpacing(2)
        for item in TOOLS:
            if item is None:
                line = QFrame(objectName="railLine")
                line.setFixedHeight(1)
                col.addSpacing(4)
                col.addWidget(line)
                col.addSpacing(4)
            else:
                col.addWidget(self._button(f"tool_{item[0]}"))
        col.addStretch(1)
        outer.addWidget(rail)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self.style_bar)
        right.addWidget(self.find_bar)
        right.addWidget(self.pdf_viewer, 1)
        outer.addLayout(right, 1)
        self.stack.addWidget(editor)
        self.setCentralWidget(self.stack)

        self._drop_overlay = QLabel(self.stack, objectName="dropOverlay")
        self._drop_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._drop_overlay.hide()

    def _dock(self, title, name, widget, area):
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        dock.setTitleBarWidget(QWidget())            # own header inside the panel
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(area, dock)
        return dock

    def _build_docks(self):
        self.thumbnail_view = ThumbnailView(self)
        panel = QWidget(objectName="panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        header = QFrame(objectName="panelHeader")
        header.setFixedHeight(44)
        head = QHBoxLayout(header)
        head.setContentsMargins(6, 0, 6, 0)
        head.setSpacing(2)
        self.outline_view = OutlineView()
        self.panel_stack = QStackedWidget()
        self.panel_stack.addWidget(self.thumbnail_view)
        self.panel_stack.addWidget(self.outline_view)
        self.panel_tabs = []
        for i, text in enumerate(("Sayfalar", "İçindekiler")):
            tab = QToolButton(text=text, checkable=True, objectName="panelTab")
            tab.clicked.connect(lambda _, n=i: self._show_panel_tab(n))
            head.addWidget(tab)
            self.panel_tabs.append(tab)
        head.addStretch(1)
        lay.addWidget(header)
        lay.addWidget(self.panel_stack, 1)
        footer = QFrame(objectName="panelFooter")
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(6, 4, 6, 4)
        foot.setSpacing(0)
        for key in ("page_up", "page_down", "rot_left", "rot_right", "page_add", "page_del"):
            foot.addWidget(self._button(key))
        lay.addWidget(footer)
        self.panel_footer = footer
        self._show_panel_tab(0)
        panel.setMinimumWidth(200)
        self.thumbnail_dock = self._dock("Sayfalar", "pages_dock", panel, Qt.DockWidgetArea.LeftDockWidgetArea)

        self.ai_assistant_content = AIAssistantDock(self)
        self.ai_assistant_content.setMinimumWidth(300)
        self.ai_dock = self._dock("Yapay zekâ", "ai_dock", self.ai_assistant_content,
                                  Qt.DockWidgetArea.RightDockWidgetArea)
        self.ai_dock.hide()
        self.resizeDocks([self.thumbnail_dock], [210], Qt.Orientation.Horizontal)

        self._action("sidebar", "Sayfa paneli", self._sync_page_panel, "Ctrl+T", "sidebar", checkable=True)
        self.act["sidebar"].setChecked(True)
        self.ai_dock.visibilityChanged.connect(lambda _: self.act["ai_panel"].setChecked(not self.ai_dock.isHidden()))

    def _show_panel_tab(self, index):
        self.panel_stack.setCurrentIndex(index)
        self.panel_footer.setVisible(index == 0)
        for i, tab in enumerate(self.panel_tabs):
            tab.setChecked(i == index)

    def _sync_page_panel(self):
        """The page panel is only useful while a document is open."""
        self.thumbnail_dock.setVisible(self.act["sidebar"].isChecked() and bool(self.pdf_handler.doc))

    def _build_menus(self):
        bar = self.menuBar()

        def menu(title, keys, parent=bar):
            m = parent.addMenu(title)
            for key in keys.split():
                m.addSeparator() if key == "|" else m.addAction(self.act[key])
            return m
        file_menu = menu("Dosya", "open")
        self.recent_menu = file_menu.addMenu("Son açılanlar")
        for key in "| save save_as print | merge merge_folder split | close quit".split():
            file_menu.addSeparator() if key == "|" else file_menu.addAction(self.act[key])
        menu("Düzen", "undo redo | copy paste duplicate delete | front back | find find_next find_prev")
        tools = menu("Araçlar", " ".join(f"tool_{t[0]}" if t else "|" for t in TOOLS))
        tools.addSeparator()
        tools.addAction(self.act["keep_tool"])
        view = menu("Görünüm", "zoom_in zoom_out zoom_100 fit_width fit_page | sidebar ai_panel |")
        looks = view.addMenu("Tema")
        self.theme_group = QActionGroup(self)
        for text, value in (("Sistemle aynı", "system"), ("Açık", "light"), ("Koyu", "dark")):
            a = looks.addAction(text, lambda m=value: self.apply_theme(m))
            a.setCheckable(True)
            a.setData(value)
            self.theme_group.addAction(a)
        menu("Sayfa", "prev next first last goto | page_add page_del | rot_left rot_right rot_180 | "
                      "page_top page_up page_down page_bottom")
        menu("Yapay Zekâ", "ai_panel | ai_summary ai_read ai_diff | ai_contract ai_invoice ai_form | ai_settings")
        menu("Yardım", "about")

    def _build_toolbar(self):
        bar = self.addToolBar("Ana araç çubuğu")
        bar.setObjectName("main_toolbar")
        bar.setMovable(False)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        bar.setIconSize(QSize(20, 20))

        def add(keys):
            for key in keys.split():
                bar.addSeparator() if key == "|" else bar.addAction(self.act[key])

        def spacer():
            w = QWidget()
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            bar.addWidget(w)
        add("sidebar | open save print | undo redo")
        spacer()
        add("prev")
        self.page_box = QSpinBox()
        self.page_box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.page_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_box.setFixedWidth(52)
        self.page_box.setKeyboardTracking(False)
        self.page_box.setToolTip("Sayfa numarası")
        self.page_total = QLabel()
        bar.addWidget(self.page_box)
        bar.addWidget(self.page_total)
        add("next | zoom_out")
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.zoom_box.setCompleter(None)
        self.zoom_box.setFixedWidth(92)
        self.zoom_box.setToolTip("Yakınlaştırma")
        self.zoom_box.addItems([f"%{z}" for z in (50, 75, 100, 125, 150, 200, 300, 400)])
        bar.addWidget(self.zoom_box)
        add("zoom_in fit_width fit_page")
        spacer()
        add("find merge split |")
        self.theme_btn = QToolButton(toolTip="Açık / koyu tema")
        theme.set_icon(self.theme_btn, "theme")
        self.theme_btn.clicked.connect(lambda: self.apply_theme("light" if theme.is_dark() else "dark"))
        bar.addWidget(self.theme_btn)
        add("ai_panel")

    def _build_status_bar(self):
        self.status_bar = self.statusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.info_label = QLabel()
        self.status_bar.addPermanentWidget(self.info_label)

    def _connect(self):
        v = self.pdf_viewer
        self.start_page.open_clicked.connect(self.open_pdf)
        self.start_page.file_clicked.connect(self._open_file)
        self.style_bar.style_changed.connect(v.apply_style)
        self.style_bar.text_action.connect(self._on_text_action)
        v.selection_changed.connect(self._update_context)
        v.tool_changed.connect(self._on_tool_changed)
        v.page_edited.connect(self._on_page_edited)
        v.zoom_changed.connect(self._on_zoom_changed)
        v.message.connect(lambda m: self.status_bar.showMessage(m, 6000))
        v.ai_requested.connect(self.ai_action_on_selection)
        v.overscrollNext.connect(self.next_page)
        v.overscrollPrevious.connect(lambda: self.previous_page(at_bottom=True))
        self.find_bar.hit_selected.connect(self._show_hit)
        self.find_bar.results_changed.connect(self._mark_hits)
        self.find_bar.closed.connect(v.setFocus)
        self.outline_view.page_requested.connect(self.display_page)
        self.thumbnail_view.itemSelectionChanged.connect(self.on_thumbnail_selected)
        self.thumbnail_view.page_moved.connect(self.on_page_moved)
        self.page_box.valueChanged.connect(lambda n: self.pdf_handler.doc and self.display_page(n - 1))
        self.page_box.editingFinished.connect(self._leave_box)
        self.zoom_box.lineEdit().editingFinished.connect(self._on_zoom_typed)
        self.zoom_box.activated.connect(lambda _: self._on_zoom_typed())
        self.app.styleHints().colorSchemeChanged.connect(
            lambda _: theme.mode() == "system" and self.apply_theme("system"))

    def _restore_settings(self):
        s = self.settings
        try:
            if s.value("geometry"):
                self.restoreGeometry(s.value("geometry"))
            if s.value("windowStateV2"):
                self.restoreState(s.value("windowStateV2"), STATE_VERSION)
        except Exception as e:
            logger.warning(f"Could not restore window state: {e}")
        if not any(scr.availableGeometry().intersects(self.frameGeometry()) for scr in QApplication.screens()):
            self.move(QApplication.primaryScreen().availableGeometry().topLeft())
        try:
            saved = json.loads(s.value("toolStyles") or "{}")
            for tool, style in saved.items():
                if tool in self.pdf_viewer.styles:
                    self.pdf_viewer.styles[tool].update(
                        {k: tuple(v) if isinstance(v, list) else v for k, v in style.items() if k in DEFAULT_STYLES[tool]})
        except (ValueError, TypeError, AttributeError) as e:
            logger.warning(f"Could not restore tool styles: {e}")
            self.pdf_viewer.styles = copy.deepcopy(DEFAULT_STYLES)
        self.act["sidebar"].setChecked(s.value("pagePanel", "true") in (True, "true"))
        self.act["keep_tool"].setChecked(s.value("keepTool", "false") in (True, "true"))
        mode = s.value("zoomMode", "width")
        self.pdf_viewer.fit_mode = mode if mode in ("width", "page") else None
        try:
            self.pdf_viewer.current_scale = min(10.0, max(0.1, float(s.value("zoomScale", 1.0))))
        except (TypeError, ValueError):
            pass
        mode = theme.normalize_mode(s.value("theme"))
        for a in self.theme_group.actions():
            a.setChecked(a.data() == mode)
        self._update_recent()

    # ------------------------------------------------------------------
    # Keeping the controls in sync
    # ------------------------------------------------------------------
    def _update_context(self):
        """Style bar and edit actions follow the selection / active tool."""
        v = self.pdf_viewer
        spec = v._editing["spec"] if v._editing else v.selected_spec()
        if spec:
            self.style_bar.show_style(spec["kind"], spec)
        elif v.text_selection:
            self.style_bar.show_text_selection()
        elif v.tool != "select":
            self.style_bar.show_style(kind_of_tool(v.tool), v.styles[v.tool])
        else:
            self.style_bar.show_idle()
        self._update_actions()

    def _update_actions(self):
        doc = bool(self.pdf_handler.doc)
        for a in self.act.values():
            if a.property("needsDoc"):
                a.setEnabled(doc)
        if not doc:
            return
        v, n, i = self.pdf_viewer, self.pdf_handler.page_count, self.current_page_index
        spec = v.selected_spec()
        for key in ("delete", "front", "back"):
            self.act[key].setEnabled(bool(spec))
        self.act["duplicate"].setEnabled(bool(spec))
        self.act["copy"].setEnabled(bool(spec or v.text_selection))
        self.act["paste"].setEnabled(bool(v.clipboard))
        for key in ("prev", "first", "page_up", "page_top"):
            self.act[key].setEnabled(i > 0)
        for key in ("next", "last", "page_down", "page_bottom"):
            self.act[key].setEnabled(i < n - 1)
        self.act["page_del"].setEnabled(n > 1)
        for key, word, label in (("undo", "Geri al", self.pdf_handler.undo_label),
                                 ("redo", "Yinele", self.pdf_handler.redo_label)):
            # Unsaved typing also counts as something to undo
            self.act[key].setEnabled(bool(label) or (key == "undo" and v._preview is not None))
            self.act[key].setText(f"{word}: {label}" if label else word)
            native = self.act[key].shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            self.act[key].setToolTip(f"{self.act[key].text()}  ({native})")

    def _on_tool_changed(self, tool):
        self.act[f"tool_{tool}"].setChecked(True)
        self.status_bar.showMessage(self.hints[tool])
        self._update_context()

    def _on_page_edited(self, page):
        self.thumbnail_view.invalidate(page)
        self.update_status_bar()
        self._update_actions()

    def _on_zoom_changed(self):
        v = self.pdf_viewer
        self.zoom_box.setEditText(f"%{round(v.current_scale * 100)}")
        self.act["fit_width"].setChecked(v.fit_mode == "width")
        self.act["fit_page"].setChecked(v.fit_mode == "page")

    def _on_zoom_typed(self):
        digits = "".join(ch for ch in self.zoom_box.currentText() if ch.isdigit())
        if digits and int(digits) != round(self.pdf_viewer.current_scale * 100):
            self.pdf_viewer.set_scale(int(digits) / 100)
        self._on_zoom_changed()
        self._leave_box()

    def _leave_box(self):
        """Gives the keyboard back to the page after typing a number."""
        if QApplication.focusWidget() in (self.page_box, self.zoom_box, self.zoom_box.lineEdit()):
            self.pdf_viewer.setFocus()

    def _focus_page_box(self):
        self.page_box.setFocus()
        self.page_box.selectAll()

    def _on_text_action(self, action):
        v = self.pdf_viewer
        if action == "copy":
            v.copy()
        elif action in ("highlight", "underline", "strikeout"):
            v.mark_text(action)
        else:
            self.ai_action_on_selection(action, v.selected_text())

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------
    def open_find(self):
        text = self.pdf_viewer.selected_text()
        self.find_bar.open_bar(self.current_page_index, text if "\n" not in text and len(text) < 100 else "")

    def _find_step(self, direction):
        if self.find_bar.isHidden():
            self.open_find()
        else:
            self.find_bar.step(direction)

    def _mark_hits(self, scroll=False):
        page, current = self.current_page_index, self.find_bar.current
        self.pdf_viewer.set_search_hits(self.find_bar.hits.get(page, []),
                                        current[1] if current and current[0] == page else -1, scroll)

    def _show_hit(self, page, _index):
        if page != self.current_page_index:
            self.display_page(page)
        self._mark_hits(scroll=True)

    def _escape(self):
        v = self.pdf_viewer
        busy = v._editing or v._action or v.tool != "select" or v.selected is not None or v.text_selection
        in_bar = QApplication.focusWidget() is self.find_bar.input
        if not self.find_bar.isHidden() and (in_bar or not busy):
            self.find_bar.close_bar()
        else:
            v.cancel()

    def undo(self):
        self._history(self.pdf_handler.undo, "Geri alındı")

    def redo(self):
        self._history(self.pdf_handler.redo, "Yinelendi")

    def _history(self, step, text):
        state = step()
        if state is None:
            return
        page = self.current_page_index if state["page"] is None else state["page"]
        same = page == self.current_page_index and self.thumbnail_view.count() == self.pdf_handler.page_count
        bar = self.pdf_viewer.verticalScrollBar().value()
        self.refresh_document_views(page)
        if same:
            self.pdf_viewer.verticalScrollBar().setValue(bar)
        self.status_bar.showMessage(f"{text}: {state['label']}", 5000)

    # ------------------------------------------------------------------
    # Recent files
    # ------------------------------------------------------------------
    def _recent(self):
        value = self.settings.value("recentFiles") or []
        return [value] if isinstance(value, str) else list(value)

    def _add_recent(self, path):
        path = os.path.abspath(path)
        self.settings.setValue("recentFiles", ([path] + [p for p in self._recent() if p != path])[:MAX_RECENT])
        self._update_recent()

    def _update_recent(self):
        files = [p for p in self._recent() if os.path.isfile(p)]
        self.recent_menu.clear()
        for p in files:
            a = self.recent_menu.addAction(os.path.basename(p), lambda f=p: self._open_file(f))
            a.setToolTip(p)
        self.recent_menu.setEnabled(bool(files))
        self.start_page.set_recent(files)

    # ------------------------------------------------------------------
    # Document lifecycle helpers
    # ------------------------------------------------------------------
    def _last_dir(self):
        d = self.settings.value("lastDir", "")
        if d and os.path.isdir(d):
            return d
        return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or os.path.expanduser("~")

    def _remember_dir(self, path):
        try:
            self.settings.setValue("lastDir", os.path.dirname(os.path.abspath(path)))
        except Exception:
            pass

    def _update_window_title(self):
        h = self.pdf_handler
        if h.doc:
            name = os.path.basename(h.filepath) if h.filepath else (h.display_name or "Adsız")
            self.setWindowTitle(f"{name}[*] — MantıPDF")
        else:
            self.setWindowTitle("MantıPDF[*]")
        self.setWindowModified(bool(h.doc and h.modified))
        self.setWindowFilePath(h.filepath or "")

    def refresh_document_views(self, page_index=None, rebuild_thumbnails=True):
        """Single place that brings every view in sync with the document.

        Must be called after any structural change (open, save, merge,
        delete, move, add, rotate) - views drop all cached PyMuPDF objects.
        """
        if page_index is None:
            page_index = self.current_page_index
        if self.pdf_handler.doc and self.pdf_handler.page_count > 0:
            page_index = max(0, min(page_index, self.pdf_handler.page_count - 1))
        else:
            page_index = -1
        if rebuild_thumbnails:
            if self.pdf_handler.doc:
                self.thumbnail_view.update_thumbnails(self.pdf_handler)
            else:
                self.thumbnail_view.clear_thumbnails()
            try:
                toc = self.pdf_handler.doc.get_toc() if self.pdf_handler.doc else []
            except Exception as e:
                logger.warning(f"Table of contents unreadable: {e}")
                toc = []
            self.outline_view.set_toc(toc)
        self.display_page(page_index)
        if rebuild_thumbnails:
            if self.pdf_handler.doc:
                self.find_bar.document_changed(self.pdf_handler)
            else:
                self.find_bar.pdf_handler = None
                self.find_bar.close_bar()
        self._update_window_title()

    def _maybe_save_changes(self) -> bool:
        """Asks to save unsaved changes. Returns False if the user cancelled."""
        self.pdf_viewer.flush()
        if not self.pdf_handler.doc or not self.pdf_handler.modified:
            return True
        reply = QMessageBox.question(
            self, "Kaydedilmemiş Değişiklikler",
            "Belgede kaydedilmemiş değişiklikler var. Kaydetmek ister misiniz?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            return bool(self.save_pdf())
        return True

    def _open_file(self, filepath, ask_save=True) -> bool:
        """Opens a document (asking for a password if needed)."""
        if not filepath:
            return False
        if ask_save and not self._maybe_save_changes():
            return False
        password = None
        if PDFHandler.needs_password(filepath):
            password, ok = QInputDialog.getText(
                self, "Parola Gerekli", f"{os.path.basename(filepath)} parola korumalı.\nParola:",
                QLineEdit.EchoMode.Password)
            if not ok:
                return False
        with BusyCursor():
            ok = self.pdf_handler.open_document(filepath, password)
        if not ok:
            QMessageBox.critical(self, "Hata", self.pdf_handler.last_error or "PDF dosyası açılamadı.")
            # The previous document (if any) is still open and valid.
            self.refresh_document_views(rebuild_thumbnails=False)
            return False
        self._remember_dir(filepath)
        self._add_recent(filepath)
        self.pdf_viewer.set_tool("select")
        self.current_page_index = 0
        self.ai_handler.reset_context()
        self.refresh_document_views(0)
        self._index_for_ai()
        return True

    def _index_for_ai(self):
        """Starts background AI indexing (text is extracted here, on the GUI thread)."""
        try:
            if self.pdf_handler.doc:
                key = f"{self.pdf_handler.filepath or self.pdf_handler.display_name}#{self.pdf_handler.revision}"
                self.ai_handler.prepare_pdf_context(self.pdf_handler.get_all_page_texts(), key)
        except Exception as e:
            logger.warning(f"AI indexing could not be started: {e}")

    def close_pdf(self):
        """Closes the current document (asking to save changes)."""
        if not self.pdf_handler.doc or not self._maybe_save_changes():
            return
        self.pdf_viewer.clear_display()
        self.pdf_handler.close_document()
        self.ai_handler.reset_context()
        self.current_page_index = -1
        self.refresh_document_views(-1)

    def open_pdf(self):
        """Opens a PDF file using a file dialog."""
        filepath, _ = QFileDialog.getOpenFileName(self, "PDF Aç", self._last_dir(), PDF_FILTER)
        if filepath:
            self._open_file(filepath)

    def save_pdf(self):
        """Saves the document to its current file (Save As if it has none)."""
        self.pdf_viewer.flush()
        if not self.pdf_handler.doc:
            self.status_bar.showMessage("Kaydedilecek belge yok.")
            return False
        if not self.pdf_handler.filepath:
            return self.save_pdf_as()
        with BusyCursor():
            ok = self.pdf_handler.save_document()
        # Saving over the open file re-opens the document -> refresh views
        self.refresh_document_views(rebuild_thumbnails=False)
        if ok:
            self.status_bar.showMessage(f"Kaydedildi: {self.pdf_handler.filepath}", 5000)
        else:
            QMessageBox.critical(self, "Kaydetme Hatası", self.pdf_handler.last_error or "Belge kaydedilemedi.")
            if not self.pdf_handler.doc:
                self.refresh_document_views(-1)
        return ok

    def save_pdf_as(self):
        """Saves the PDF file with a new name."""
        self.pdf_viewer.flush()
        if not self.pdf_handler.doc:
            self.status_bar.showMessage("Kaydedilecek belge yok.")
            return False
        suggested = self.pdf_handler.filepath or os.path.join(
            self._last_dir(), os.path.splitext(self.pdf_handler.display_name or "belge")[0] + ".pdf")
        filepath, _ = QFileDialog.getSaveFileName(self, "Farklı Kaydet", suggested, "PDF Dosyaları (*.pdf)")
        if not filepath:
            return False
        if not filepath.lower().endswith(".pdf"):
            filepath += ".pdf"
        with BusyCursor():
            ok = self.pdf_handler.save_document(filepath)
        self.refresh_document_views(rebuild_thumbnails=False)
        if ok:
            self._remember_dir(filepath)
            self.status_bar.showMessage(f"Belge kaydedildi: {filepath}", 5000)
        else:
            QMessageBox.critical(self, "Kaydetme Hatası", self.pdf_handler.last_error or f"Belge kaydedilemedi: {filepath}")
        return ok

    def display_page(self, page_index, at_bottom=False):
        """Displays the page at the given index."""
        if self.pdf_handler.doc and 0 <= page_index < self.pdf_handler.page_count:
            self.stack.setCurrentIndex(1)
            self.pdf_viewer.display_page(self.pdf_handler, page_index, at_bottom)
            self.current_page_index = page_index
            self.thumbnail_view.select_page(page_index)
        else:
            self.pdf_viewer.clear_display()
            self.current_page_index = -1 if not self.pdf_handler.doc else 0
            self.thumbnail_view.select_page(-1)
            self.stack.setCurrentIndex(0)
        self._sync_page_panel()
        self.find_bar.set_page(self.current_page_index)
        self._mark_hits()
        self.outline_view.show_page(self.current_page_index)
        self.update_status_bar()
        self._update_context()

    def update_status_bar(self):
        """Page number, page size and file name."""
        h = self.pdf_handler
        n = h.page_count if h.doc else 0
        self.page_box.blockSignals(True)
        self.page_box.setRange(1 if n else 0, n)
        self.page_box.setValue(self.current_page_index + 1 if n else 0)
        self.page_box.blockSignals(False)
        self.page_box.setEnabled(n > 0)
        self.zoom_box.setEnabled(n > 0)
        self.page_total.setText(f" / {n} ")
        self._on_zoom_changed()
        if n:
            w, ht = self.pdf_viewer.page_size
            state = "Kaydedilmedi" if h.modified else "Kaydedildi"
            self.info_label.setText(f"{w / 72 * 25.4:.0f} × {ht / 72 * 25.4:.0f} mm    {state}")
        else:
            self.info_label.setText("")
        self._update_window_title()

    def on_thumbnail_selected(self):
        """Slot connected to thumbnail selection changes."""
        selected_items = self.thumbnail_view.selectedItems()
        if selected_items:
            page_num = self.thumbnail_view.row(selected_items[0])
            if 0 <= page_num < self.pdf_handler.page_count and page_num != self.current_page_index:
                self.display_page(page_num)

    def on_page_moved(self, from_index, to_index):
        """Handles the reordering of pages from the thumbnail view."""
        self.pdf_viewer.flush()
        if self.pdf_handler.move_page(from_index, to_index):
            self.current_page_index = to_index
        elif self.pdf_handler.last_error:
            QMessageBox.warning(self, "Hata", self.pdf_handler.last_error)
        # Always rebuild: the view must reflect the real document order
        self.refresh_document_views(self.current_page_index)

    def move_selected_page(self, direction):
        """Moves the current page using the reorder buttons."""
        if not self.pdf_handler.doc:
            return
        from_index = self.current_page_index
        page_count = self.pdf_handler.page_count
        targets = {"top": 0, "up": from_index - 1, "down": from_index + 1, "bottom": page_count - 1}
        to_index = targets.get(direction)
        if to_index is not None and 0 <= to_index < page_count and from_index != to_index:
            self.on_page_moved(from_index, to_index)

    def previous_page(self, at_bottom=False):
        """Displays the previous page."""
        if self.pdf_handler.doc and self.current_page_index > 0:
            self.display_page(self.current_page_index - 1, at_bottom)

    def next_page(self):
        """Displays the next page."""
        if self.pdf_handler.doc and self.current_page_index < self.pdf_handler.page_count - 1:
            self.display_page(self.current_page_index + 1)
            
    def first_page(self):
        """Displays the first page of the document."""
        if self.pdf_handler.doc and self.pdf_handler.page_count > 0:
            self.display_page(0)
            
    def last_page(self):
        """Displays the last page of the document."""
        if self.pdf_handler.doc and self.pdf_handler.page_count > 0:
            self.display_page(self.pdf_handler.page_count - 1)

    def print_pdf(self):
        """Prints the PDF file using QPrinter and QPrintDialog."""
        if not self.pdf_handler.doc:
            self.status_bar.showMessage("Yazdırılacak belge yok.")
            return
            
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("Yazdır")
        
        # Set default print range to all pages
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintToFile, True)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, True)
        dialog.setMinMax(1, self.pdf_handler.page_count)
        
        if dialog.exec() == QPrintDialog.DialogCode.Accepted:
            # User clicked print
            try:
                # Get selected page range
                from_page, to_page = 0, self.pdf_handler.page_count - 1
                if dialog.printRange() == QPrintDialog.PrintRange.PageRange:
                    from_page = max(0, dialog.fromPage() - 1)
                    to_page = min(to_page, dialog.toPage() - 1)
                # Print the document
                self._print_document(printer, from_page, to_page)
                self.status_bar.showMessage(f"Yazdırıldı: Sayfa {from_page+1} - {to_page+1}")
            except Exception as e:
                logger.error(f"Error printing document: {e}")
                QMessageBox.warning(self, "Hata", f"Yazdırma hatası: {e}")
        else:
            self.status_bar.showMessage("Yazdırma iptal edildi.")
    
    def _print_document(self, printer, from_page, to_page):
        """Handles the actual printing of the document."""
        painter = QPainter()
        dpi = min(300, max(150, printer.resolution()))
        for i in range(from_page, to_page + 1):
            # Orientation follows each page
            page = self.pdf_handler.get_page(i)
            landscape = page is not None and page.rect.width > page.rect.height
            printer.setPageOrientation(QPageLayout.Orientation.Landscape if landscape
                                       else QPageLayout.Orientation.Portrait)
            if i == from_page:
                if not painter.begin(printer):
                    raise RuntimeError("Yazıcı başlatılamadı.")
            else:
                printer.newPage()
            pixmap = self.pdf_handler.get_page_pixmap(i, scale=dpi / 72)
            if pixmap is None:
                continue
            area = printer.pageRect(QPrinter.Unit.DevicePixel).toRect()
            size = pixmap.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawPixmap(QRect((area.width() - size.width()) // 2, (area.height() - size.height()) // 2,
                                     size.width(), size.height()), pixmap)
        painter.end()

    def add_page(self):
        """Adds a new blank page after the current page."""
        if not self._check_doc_open():
            return
        new_index = self.current_page_index + 1
        if self.pdf_handler.add_blank_page(index=new_index):
            self.refresh_document_views(new_index)
        else:
            QMessageBox.warning(self, "Hata", self.pdf_handler.last_error or "Boş sayfa eklenemedi.")

    def delete_page(self):
        """Deletes the current page from the document (after confirmation)."""
        if not self.pdf_handler.doc or not (0 <= self.current_page_index < self.pdf_handler.page_count):
            self.status_bar.showMessage("Silinecek sayfa seçilmedi.")
            return
        if self.pdf_handler.page_count <= 1:
            QMessageBox.information(self, "Sayfa Silinemez",
                                    "Belgedeki son sayfa silinemez. Bir PDF en az bir sayfa içermelidir.")
            return
        page_to_delete = self.current_page_index
        reply = QMessageBox.question(self, "Sayfayı Sil",
                                     f"Sayfa {page_to_delete + 1} silinsin mi?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.Yes)
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self.pdf_handler.delete_page(page_to_delete):
            self.refresh_document_views(min(page_to_delete, self.pdf_handler.page_count - 1))
            self.status_bar.showMessage(f"Sayfa {page_to_delete + 1} silindi.", 5000)
        else:
            QMessageBox.warning(self, "Hata", self.pdf_handler.last_error or f"Sayfa {page_to_delete + 1} silinemedi.")
            self.refresh_document_views()

    def rotate_left(self):
        """Rotates the current page 90 degrees counter-clockwise (saat yönünün tersine)."""
        self.rotate_page(270) # 270 derece = saat yönünün tersine 90 derece

    def rotate_right(self):
        """Rotates the current page 90 degrees clockwise (saat yönünde)."""
        self.rotate_page(90) # 90 derece = saat yönünde 90 derece

    def rotate_180(self):
        """Rotates the current page 180 degrees."""
        self.rotate_page(180) # 180 derece = sayfayı baş aşağı çevirme

    def rotate_page(self, angle):
        """Rotates the current page by the specified angle and updates views."""
        idx = self.current_page_index
        if not (self.pdf_handler.doc and 0 <= idx < self.pdf_handler.page_count):
            self.status_bar.showMessage("Döndürülecek sayfa yüklü değil.")
            return
        if self.pdf_handler.rotate_page(idx, angle):
            self.display_page(idx)
            self.thumbnail_view.invalidate(idx)
        else:
            QMessageBox.warning(self, "Hata", self.pdf_handler.last_error or "Sayfa döndürülemedi.")

    def _merge_files(self, paths):
        """Appends files to the open document and refreshes the UI once."""
        self.pdf_viewer.flush()
        if not paths:
            return
        with BusyCursor():
            ok, errors = self.pdf_handler.merge_documents(paths)
        self.refresh_document_views(self.current_page_index)
        if ok:
            self._index_for_ai()
        if errors:
            QMessageBox.warning(self, "Birleştirme",
                                f"{len(paths)} dosyadan {ok} tanesi eklendi.\n\nEklenemeyenler:\n" + "\n".join(errors[:15]))
        else:
            self.status_bar.showMessage(f"{ok} dosya eklendi.", 5000)

    def merge_pdf(self):
        """Merges one or more PDFs into the current one."""
        if not self.pdf_handler.doc:
            QMessageBox.warning(self, "Hata", "Dosya birleştirmek için önce bir belge açın.")
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Birleştirilecek PDF'leri Seç", self._last_dir(), PDF_FILTER)
        if paths:
            self._remember_dir(paths[0])
            self._merge_files(paths)

    def merge_pdfs_in_folder(self):
        """Seçilen klasördeki PDF dosyalarını kullanıcı sırasına göre birleştirir."""
        from gui.merge_folder_dialog import MergeFolderDialog
        dialog = MergeFolderDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        pdf_paths = dialog.get_ordered_file_paths()
        if not pdf_paths:
            QMessageBox.information(self, "Birleştirme", "Birleştirilecek PDF bulunamadı.")
            return
        if not self.pdf_handler.doc:
            # No document open: open the first file, append the rest
            if not self._open_file(pdf_paths[0]):
                return
            pdf_paths = pdf_paths[1:]
        self._merge_files(pdf_paths)

    def split_pdf(self):
        """Splits the current PDF into separate files based on user selection."""
        if not self.pdf_handler.doc:
            QMessageBox.warning(self, "Hata", "PDF bölmek için önce bir PDF dosyası açın.")
            return
        from gui.split_dialog import SplitDialog
        dialog = SplitDialog(self, self.pdf_handler.page_count)
        if dialog.exec() != SplitDialog.DialogCode.Accepted:
            return
        output_dir = dialog.output_dir
        page_ranges = dialog.get_page_ranges()
        split_all = dialog.split_all_radio.isChecked()
        with BusyCursor():
            created_files = self.pdf_handler.split_pdf(output_dir, split_all, page_ranges)
        if created_files:
            msg = f"{len(created_files)} PDF dosyası oluşturuldu.\n\nKonum: {output_dir}"
            if self.pdf_handler.last_error:
                msg += f"\n\nBazı dosyalar oluşturulamadı:\n{self.pdf_handler.last_error}"
            QMessageBox.information(self, "PDF Bölme", msg)
            self.status_bar.showMessage(f"{len(created_files)} PDF dosyası oluşturuldu.", 5000)
        else:
            QMessageBox.warning(self, "PDF Bölme Başarısız",
                                self.pdf_handler.last_error or "PDF dosyası bölünürken bir hata oluştu.")

    def apply_theme(self, mode):
        """Applies 'light', 'dark' or 'system' and remembers the choice."""
        theme.apply(self.app, mode)
        theme.refresh_icons(self)
        for a in self.theme_group.actions():
            a.setChecked(a.data() == theme.mode())
        self.settings.setValue("theme", theme.mode())
        self.pdf_viewer.canvas.update()

    def show_about_dialog(self):
        """Shows the About dialog."""
        dialog = AboutDialog(self)
        dialog.exec()

    def show_ai_settings(self):
        """Shows the AI settings dialog."""
        dialog = AISettingsDialog(self)
        dialog.exec()

    def ai_summarize_doc(self):
        """Triggers AI document summarization (runs in background)."""
        if not self._check_doc_open():
            return
        self.show_ai_dock()
        self.ai_assistant_content.add_message("Belge özetleniyor, lütfen bekleyin...", "ai")
        text = self.pdf_handler.get_text_range(0, 5)[:15000]
        if not text.strip():
            self.ai_assistant_content.add_message("Belgede okunabilir metin bulunamadı (taranmış bir PDF olabilir).", "ai")
            return
        prompt = f"Lütfen aşağıdaki PDF içeriğini maddeler halinde özetle:\n\n{text}"
        self.ai_handler.generate_response_async(prompt, system_prompt="Sen profesyonel bir özetleme asistanısın.",
                                                use_context=False)

    def toggle_ai_assistant(self):
        """Shows or hides the AI Assistant dock widget."""
        if not self.ai_dock.isHidden():
            self.ai_dock.hide()
        else:
            self.show_ai_dock()

    def show_ai_dock(self):
        """Ensures the AI dock is visible and at the front."""
        self.ai_dock.show()
        self.ai_dock.raise_()

    def ai_action_on_selection(self, action_type, text):
        """Performs an AI action on the currently selected text."""
        if not text:
            return
        self.show_ai_dock()
        prompts = {
            "açıkla": f"Lütfen şu metni açıkla ve varsa karmaşık terimleri basitleştir:\n\n{text}",
            "özetle": f"Lütfen şu metni kısaca özetle:\n\n{text}",
            "çevir": f"Lütfen şu metni anlamını koruyarak Türkçeye çevir:\n\n{text}",
            "akademik": f"Lütfen şu metni anlamını koruyarak akademik bir dille yeniden yaz:\n\n{text}",
            "sadeleştir": f"Lütfen şu metni herkesin anlayabileceği şekilde (plain language) sadeleştir:\n\n{text}",
            "profesyonel": f"Lütfen şu metni kurumsal ve profesyonel bir tonla yeniden yaz:\n\n{text}"
        }
        prompt = prompts.get(action_type, f"Şu metin üzerinde işlem yap: {text}")
        self.ai_assistant_content.add_message(f"Seçili metin için '{action_type}' işlemi başlatıldı...", "ai")
        self.ai_handler.generate_response_async(prompt, use_context=False)

    def ai_analyze_contract(self):
        """Analyzes the current PDF as a contract."""
        if not self._check_doc_open():
            return
        self.show_ai_dock()
        self.ai_assistant_content.add_message("Sözleşme analizi yapılıyor, bu biraz zaman alabilir...", "ai")
        text = self.pdf_handler.get_text_range(0, 15)[:40000]
        self.ai_handler.run_async(self.prof_handler.analyze_contract, text,
                                  on_result=lambda r: r and self.ai_assistant_content.add_message(r, "ai"))

    def ai_extract_invoice(self):
        """Extracts invoice data from the current PDF."""
        if not self._check_doc_open():
            return
        self.show_ai_dock()
        self.ai_assistant_content.add_message("Fatura verileri ayıklanıyor...", "ai")
        text = self.pdf_handler.get_text_range(0, 2)
        self.ai_handler.run_async(self.prof_handler.extract_invoice_data, text,
                                  on_result=lambda r: r and self.ai_assistant_content.add_message(r, "ai"))

    def ai_form_assistant(self):
        """Detects form fields and suggests values."""
        if not self._check_doc_open():
            return
        self.show_ai_dock()
        try:
            fields = self.form_handler.detect_form_fields(self.pdf_handler.doc)
        except Exception as e:
            logger.error(f"Form field detection failed: {e}")
            fields = []
        if not fields:
            self.ai_assistant_content.add_message("Bu belgede etkileşimli form alanı tespit edilemedi.", "ai")
            return
        self.ai_assistant_content.add_message(
            f"Belgede {len(fields)} adet form alanı tespit edildi. Öneriler hazırlanıyor...", "ai")
        context = self.pdf_handler.get_text_range(0, 3)

        def show(suggestions):
            if suggestions:
                msg = "### Form Önerileri\n\n"
                for field, val in suggestions.items():
                    msg += f"- **{field}**: {val}\n"
                msg += "\n*Formu bu verilerle doldurmak için tıklayın (Yakında)*"
                self.ai_assistant_content.add_message(msg, "ai")
            else:
                self.ai_assistant_content.add_message("Form alanları için öneri oluşturulamadı.", "ai")

        self.ai_handler.run_async(self.form_handler.suggest_form_values, fields, context, on_result=show)

    def ai_compare_docs(self):
        """Compares current PDF with another one semantically."""
        if not self._check_doc_open():
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Karşılaştırılacak PDF'i Seç", self._last_dir(), PDF_FILTER)
        if not file_path:
            return
        other = PDFHandler()
        if not other.open_document(file_path):
            QMessageBox.warning(self, "Hata", other.last_error or "Belge açılamadı.")
            return
        try:
            text2 = other.get_text_range(0, 5)
        finally:
            other.close_document()
        text1 = self.pdf_handler.get_text_range(0, 5)

        self.show_ai_dock()
        self.ai_assistant_content.add_message(
            f"'{os.path.basename(file_path)}' ile anlamsal karşılaştırma yapılıyor...", "ai")
        prompt = (
            "Aşağıdaki iki metni anlamsal olarak karşılaştır. Sadece metin farklarını değil, "
            "içerik, ton ve ana fikir farklarını da belirt. Maddeler halinde özetle.\n\n"
            f"BELGE 1:\n{text1[:4000]}\n\nBELGE 2:\n{text2[:4000]}"
        )
        self.ai_handler.generate_response_async(prompt, system_prompt="Sen uzman bir belge analistisin.",
                                                use_context=False)

    def ai_analyze_readability(self):
        """Analyzes readability level of the current page."""
        if not self._check_doc_open():
            return
        self.show_ai_dock()
        text = self.pdf_handler.extract_text(max(0, self.current_page_index)) or ""
        if not text.strip():
            self.ai_assistant_content.add_message("Bu sayfada okunabilir metin bulunamadı.", "ai")
            return
        prompt = (
            "Aşağıdaki metnin okunabilirlik seviyesini (A1-C2 arası) analiz et. "
            f"Cümle yapısı, kelime dağarcığı ve karmaşıklık açısından değerlendir.\n\nMetin: {text[:8000]}"
        )
        self.ai_assistant_content.add_message("Okunabilirlik analizi yapılıyor...", "ai")
        self.ai_handler.generate_response_async(prompt, use_context=False)

    def _check_doc_open(self):
        """Helper to check if a document is open."""
        if not self.pdf_handler or not self.pdf_handler.doc:
            QMessageBox.warning(self, "Hata", "Lütfen önce bir PDF dosyası açın.")
            self.status_bar.showMessage("Hata: PDF dosyası açık değil.")
            return False
        return True

    # --- Resize ---
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._drop_overlay.isHidden():
            self._drop_overlay.setGeometry(self.stack.rect().adjusted(12, 12, -12, -12))

    # --- Drag and Drop ---
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            pdf_urls = [u for u in event.mimeData().urls() if u.toLocalFile().lower().endswith('.pdf')]
            if pdf_urls:
                event.acceptProposedAction()
                self._show_drop_overlay(len(pdf_urls))
                return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent):
        if event.mimeData().hasUrls():
            pdf_urls = [u for u in event.mimeData().urls() if u.toLocalFile().lower().endswith('.pdf')]
            if pdf_urls:
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent):
        self._hide_drop_overlay()

    def dropEvent(self, event: QDropEvent):
        self._hide_drop_overlay()
        pdf_paths = [u.toLocalFile() for u in event.mimeData().urls()
                     if u.isLocalFile() and u.toLocalFile().lower().endswith('.pdf')]
        if not pdf_paths:
            event.ignore()
            return
        event.acceptProposedAction()
        # Handle after the drop event returns: modal dialogs inside a drop
        # handler block the OS drag source (notably on macOS / Windows).
        QTimer.singleShot(0, lambda: self._handle_dropped_files(pdf_paths))

    def _show_drop_overlay(self, file_count: int):
        if self.pdf_handler.doc:
            text = (f"{file_count} PDF dosyası\n\nYeni belge olarak aç\nveya mevcut belgeye ekle")
        else:
            text = f"{file_count} PDF dosyası\n\nBırakın: Aç"
        self._drop_overlay.setText(text)
        self._drop_overlay.setGeometry(self.stack.rect().adjusted(12, 12, -12, -12))
        self._drop_overlay.show()
        self._drop_overlay.raise_()

    def _hide_drop_overlay(self):
        self._drop_overlay.hide()

    def _handle_dropped_files(self, pdf_paths: list):
        if not self.pdf_handler.doc:
            if self._open_file(pdf_paths[0]):
                self._merge_files(pdf_paths[1:])
            return

        names = "\n".join(os.path.basename(p) for p in pdf_paths[:20])
        msg = QMessageBox(self)
        msg.setWindowTitle("PDF Bırakıldı")
        msg.setText(f"Aşağıdaki dosyalar bırakıldı:\n{names}\n\nNe yapmak istiyorsunuz?")
        open_btn = msg.addButton("Yeni Belge Olarak Aç", QMessageBox.ButtonRole.AcceptRole)
        add_btn = msg.addButton("Mevcut Belgeye Ekle", QMessageBox.ButtonRole.ActionRole)
        msg.addButton("İptal", QMessageBox.ButtonRole.RejectRole)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == open_btn:
            if self._open_file(pdf_paths[0]):
                self._merge_files(pdf_paths[1:])
        elif clicked == add_btn:
            self._merge_files(pdf_paths)

    def _merge_file(self, filepath: str):
        self._merge_files([filepath])

    # --- Window close event ---
    def closeEvent(self, event):
        """Handle the window close event (asks to save unsaved changes)."""
        if not self._maybe_save_changes():
            event.ignore()
            return
        try:
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("windowStateV2", self.saveState(STATE_VERSION))
            self.settings.setValue("zoomScale", self.pdf_viewer.current_scale)
            self.settings.setValue("zoomMode", self.pdf_viewer.fit_mode or "")
            self.settings.setValue("toolStyles", json.dumps(self.pdf_viewer.styles))
            self.settings.setValue("pagePanel", self.act["sidebar"].isChecked())
            self.settings.setValue("keepTool", self.pdf_viewer.keep_tool)
        except Exception as e:
            logger.warning(f"Could not save settings: {e}")
        self.pdf_viewer.clear_display()
        self.pdf_handler.close_document()
        super().closeEvent(event)
