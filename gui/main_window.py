import sys
import os
import logging

import qt_material
from PyQt6.QtGui import QAction, QIcon, QPainter, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import (QMainWindow, QApplication, QLabel, QMenuBar, QFileDialog, QComboBox, QPushButton,
                             QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QMessageBox, QInputDialog, QLineEdit)
from PyQt6.QtCore import Qt, QSettings, QStandardPaths
from PyQt6.QtPrintSupport import QPrinter, QPrintDialog
from qt_material import apply_stylesheet, set_icons_theme, get_theme

from core.pdf_handler import PDFHandler
from gui.pdf_viewer import PDFViewer
from gui.thumbnail_view import ThumbnailView
from gui.toolbar_manager import ToolbarManager
from gui.svg_utils import get_icon_for_theme
from gui.properties_bar import PropertiesBar
from gui.about_dialog import AboutDialog
from gui.ai_settings_dialog import AISettingsDialog
from core.ai_handler import AIHandler
from gui.ai_assistant_dock import AIAssistantDock
from core.professional_handler import ProfessionalHandler
from core.form_handler import FormHandler

logger = logging.getLogger("main_window")

PDF_FILTER = "PDF Dosyaları (*.pdf);;Tüm Dosyalar (*)"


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
        """Initialize the main window."""
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("MantiPDF Editor")
        self.setGeometry(100, 100, 1200, 800) # x, y, width, height

        self.settings = QSettings("MantiPDF", "Editor")
        self.current_theme = self.settings.value("theme", "dark_teal")
        # self.apply_theme(self.current_theme) # MOVED: Apply theme after UI is built
        
        # Uygulama başlangıcında tema bazlı SVG ikonlarını hazırla
        self._prepare_themed_icons()

        # Initialize PDF Handler
        self.pdf_handler = PDFHandler()
        self.current_page_index = 0

        # Initialize PDF viewer
        self.pdf_viewer = PDFViewer(self)
        self.edit_buttons = {} # Store edit buttons for toggle management
        
        # Initialize AI Handler
        self.ai_handler = AIHandler()
        self.prof_handler = ProfessionalHandler(self.ai_handler)
        self.form_handler = FormHandler(self.ai_handler)
        
        # Setup central area with Properties Bar
        self.central_container = QWidget()
        self.central_layout = QVBoxLayout(self.central_container)
        self.central_layout.setContentsMargins(0, 0, 0, 0)
        self.central_layout.setSpacing(0)
        
        self.properties_bar = PropertiesBar(self)
        self.central_layout.addWidget(self.properties_bar)
        self.central_layout.addWidget(self.pdf_viewer)
        
        self.setCentralWidget(self.central_container)
        
        # Connect properties bar signals
        self.properties_bar.properties_changed.connect(self.pdf_viewer.set_properties)
        self.pdf_viewer.annotation_selected.connect(self.on_annotation_selected)
        self.pdf_viewer.annotation_deselected.connect(self.on_annotation_deselected)

        # Initialize Thumbnail view
        self.thumbnail_view = ThumbnailView(self)
        self.thumbnail_view.itemSelectionChanged.connect(self.on_thumbnail_selected)
        self.thumbnail_view.page_moved.connect(self.on_page_moved)

        # Create Dock Widget for Thumbnails and reorder buttons
        self.thumbnail_dock = QDockWidget("Pages", self)
        self.thumbnail_dock.setObjectName("thumbnail_dock")
        thumbnail_container = QWidget()
        thumbnail_layout = QVBoxLayout(thumbnail_container)
        thumbnail_layout.setContentsMargins(0, 0, 0, 0)
        thumbnail_layout.setSpacing(5)

        thumbnail_layout.addWidget(self.thumbnail_view)

        # Create reorder buttons
        reorder_toolbar = QHBoxLayout()
        icons_dir = os.path.join(os.path.dirname(__file__), 'icons')
        
        # Use themed icons
        self.move_to_top_btn = QPushButton("")
        self.move_up_btn = QPushButton("")
        self.move_down_btn = QPushButton("")
        self.move_to_bottom_btn = QPushButton("")
        
        # Initial icons
        self.move_to_top_btn.setIcon(QIcon(get_icon_for_theme("move-top.svg", self.current_theme, icons_dir)))
        self.move_up_btn.setIcon(QIcon(get_icon_for_theme("move-up.svg", self.current_theme, icons_dir)))
        self.move_down_btn.setIcon(QIcon(get_icon_for_theme("move-down.svg", self.current_theme, icons_dir)))
        self.move_to_bottom_btn.setIcon(QIcon(get_icon_for_theme("move-bottom.svg", self.current_theme, icons_dir)))

        self.move_to_top_btn.setToolTip("Move Page to Top")
        self.move_up_btn.setToolTip("Move Page Up")
        self.move_down_btn.setToolTip("Move Page Down")
        self.move_to_bottom_btn.setToolTip("Move Page to Bottom")

        reorder_toolbar.addWidget(self.move_to_top_btn)
        reorder_toolbar.addWidget(self.move_up_btn)
        reorder_toolbar.addWidget(self.move_down_btn)
        reorder_toolbar.addWidget(self.move_to_bottom_btn)

        thumbnail_layout.addLayout(reorder_toolbar)

        self.thumbnail_dock.setWidget(thumbnail_container)
        self.thumbnail_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.thumbnail_dock)

        # Connect reorder button signals
        self.move_to_top_btn.clicked.connect(lambda: self.move_selected_page("top"))
        self.move_up_btn.clicked.connect(lambda: self.move_selected_page("up"))
        self.move_down_btn.clicked.connect(lambda: self.move_selected_page("down"))
        self.move_to_bottom_btn.clicked.connect(lambda: self.move_selected_page("bottom"))

        # Initialize AI Assistant Dock
        self.ai_assistant_content = AIAssistantDock(self)
        self.ai_dock = QDockWidget("AI Asistanı", self)
        self.ai_dock.setObjectName("ai_assistant_dock")
        self.ai_dock.setWidget(self.ai_assistant_content)
        self.ai_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.ai_dock)
        self.ai_dock.hide() # Hidden by default

        # Initialize toolbar manager
        self.toolbar_manager = ToolbarManager(self)
        
        # Register thumbnail move buttons to toolbar manager for theme updates
        self.toolbar_manager.button_icons[self.move_to_top_btn] = "move-top"
        self.toolbar_manager.button_icons[self.move_up_btn] = "move-up"
        self.toolbar_manager.button_icons[self.move_down_btn] = "move-down"
        self.toolbar_manager.button_icons[self.move_to_bottom_btn] = "move-bottom"

        self.create_menu_bar()
        self.create_toolbars()

        self.create_status_bar()

        # Restore window geometry and state (including toolbars and docks)
        try:
            geometry = self.settings.value("geometry")
            if geometry:
                self.restoreGeometry(geometry)
            state = self.settings.value("windowState")
            if state:
                self.restoreState(state)
        except Exception as e:
            logger.warning(f"Could not restore window state: {e}")
        
        # Ensure window is visible on screen
        geometry = self.geometry()
        screen = self.screen().availableGeometry()
        if not screen.intersects(geometry):
            self.setGeometry(screen.center().x() - 600, screen.center().y() - 400, 1200, 800)
            # Center on screen
            frameGm = self.frameGeometry()
            screen = QApplication.primaryScreen().availableGeometry().center()
            frameGm.moveCenter(screen)
            self.move(frameGm.topLeft())

        # Restore zoom level
        saved_scale = self.settings.value("zoomScale", 1.0) # Default to 100%
        try:
            scale_factor = float(saved_scale)
            # Ensure the page is loaded *before* setting scale if possible,
            # but we might not have a page yet. set_scale handles this.
            self.pdf_viewer.set_scale(scale_factor)
        except (ValueError, TypeError): # Catch TypeError if value isn't convertible
            logger.warning(f"Warning: Could not restore zoom scale from settings ('{saved_scale}'). Using default.")
            self.pdf_viewer.set_scale(1.0)


        # Initial theme is now applied in main.py BEFORE window creation
        # self.apply_theme(self.current_theme) # REMOVED

        # Connect overscroll signals for page navigation
        self.pdf_viewer.overscrollNext.connect(self.next_page)
        self.pdf_viewer.overscrollPrevious.connect(self.previous_page)

        # Drag-and-drop support
        self.setAcceptDrops(True)
        self._drop_overlay = QLabel(self.central_container)
        self._drop_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._drop_overlay.setWordWrap(True)
        self._drop_overlay.hide()

        self.pdf_viewer.clear_display()

    def create_menu_bar(self):
        """Create the application's menu bar."""
        menu_bar = QMenuBar(self)
        self.setMenuBar(menu_bar) # Set menu bar early

        # --- File Menu ---
        file_menu = menu_bar.addMenu("File")
        self.add_menu_action(file_menu, "Open PDF", self.open_pdf, "Ctrl+O", "open")
        self.add_menu_action(file_menu, "Save PDF", self.save_pdf, "Ctrl+S", "file-save")
        self.add_menu_action(file_menu, "Save As...", self.save_pdf_as, "Ctrl+Shift+S", "file-save-as")
        self.add_menu_action(file_menu, "Print", self.print_pdf, "Ctrl+P", "print")
        file_menu.addSeparator()
        self.add_menu_action(file_menu, "Close Document", self.close_pdf, "Ctrl+W")
        self.add_menu_action(file_menu, "Quit", self.close, "Ctrl+Q")

        # --- Edit Menu ---
        edit_menu = menu_bar.addMenu("Edit")
        self.add_menu_action(edit_menu, "Select", lambda checked=False, m="select": self._activate_tool(m), shortcut="V", icon_name="tool-select")
        edit_menu.addSeparator()
        self.add_menu_action(edit_menu, "Add Note", lambda checked=False, m="note": self._activate_tool(m), icon_name="edit-add-note")
        self.add_menu_action(edit_menu, "Add Text", lambda checked=False, m="text": self._activate_tool(m), icon_name="edit-add-text")
        self.add_menu_action(edit_menu, "Add Line", lambda checked=False, m="line": self._activate_tool(m), icon_name="edit-add-line")
        self.add_menu_action(edit_menu, "Highlight", lambda checked=False, m="highlight": self._activate_tool(m), icon_name="edit-highlight")
        self.add_menu_action(edit_menu, "Add Circle", lambda checked=False, m="circle": self._activate_tool(m), icon_name="edit-add-circle")
        self.add_menu_action(edit_menu, "Add Stamp", lambda checked=False, m="stamp": self._activate_tool(m), icon_name="edit-add-stamp")

        # --- View Menu ---
        view_menu = menu_bar.addMenu("View")
        self.add_menu_action(view_menu, "Zoom In", self.zoom_in, "Ctrl++", "zoom-in")
        self.add_menu_action(view_menu, "Zoom Out", self.zoom_out, "Ctrl+-", "zoom-out")
        self.add_menu_action(view_menu, "Zoom Fit", self.zoom_fit, icon_name="zoom-fit")
        self.add_menu_action(view_menu, "Zoom Width", self.zoom_width, icon_name="zoom-width")
        view_menu.addSeparator()
        toggle_thumbs_action = self.thumbnail_dock.toggleViewAction()
        toggle_thumbs_action.setText("Toggle Page Thumbnails")
        toggle_thumbs_action.setShortcut("Ctrl+T")
        view_menu.addAction(toggle_thumbs_action)

        # --- Page Menu ---
        page_menu = menu_bar.addMenu("Page")
        self.add_menu_action(page_menu, "First Page", self.first_page, "Home", "go-first-page")
        self.add_menu_action(page_menu, "Previous Page", self.previous_page, "PgUp", "go-previous")
        self.add_menu_action(page_menu, "Next Page", self.next_page, "PgDown", "go-next")
        self.add_menu_action(page_menu, "Last Page", self.last_page, "End", "go-last-page")
        page_menu.addSeparator()
        self.add_menu_action(page_menu, "Rotate Left", self.rotate_left, "Ctrl+Shift+L", "page-rotate-left")
        self.add_menu_action(page_menu, "Rotate Right", self.rotate_right, "Ctrl+Shift+R", "page-rotate-right")
        self.add_menu_action(page_menu, "Rotate 180", self.rotate_180, icon_name="page-rotate-180")
        page_menu.addSeparator()
        self.add_menu_action(page_menu, "Add Blank Page", self.add_page, "Ctrl+Shift+N", "page-add")
        self.add_menu_action(page_menu, "Delete Current Page", self.delete_page, "Ctrl+Shift+D", "page-delete")

        # --- Tools Menu ---
        tools_menu = menu_bar.addMenu("Tools")
        self.add_menu_action(tools_menu, "Merge PDF...", self.merge_pdf, icon_name="tool-merge")
        self.add_menu_action(tools_menu, "Merge PDF in Folder...", self.merge_pdfs_in_folder)
        self.add_menu_action(tools_menu, "Split PDF...", self.split_pdf, icon_name="tool-split")

        # --- AI Menu ---
        ai_menu = menu_bar.addMenu("AI")
        self.add_menu_action(ai_menu, "AI Ayarları...", self.show_ai_settings, icon_name="settings")
        ai_menu.addSeparator()
        self.add_menu_action(ai_menu, "Belgeyi Özetle", self.ai_summarize_doc, icon_name="edit-add-note")
        self.add_menu_action(ai_menu, "AI Sohbet...", self.toggle_ai_assistant, icon_name="help-about")
        
        # --- Professional AI Menu ---
        prof_menu = menu_bar.addMenu("Profesyonel")
        self.add_menu_action(prof_menu, "Sözleşme Analizi", self.ai_analyze_contract, icon_name="file-save")
        self.add_menu_action(prof_menu, "Fatura Veri Çıkarımı", self.ai_extract_invoice, icon_name="tool-split")
        self.add_menu_action(prof_menu, "Form Doldurma Asistanı", self.ai_form_assistant, icon_name="edit-copy")

        # --- Analysis AI Menu ---
        analysis_menu = menu_bar.addMenu("Analiz")
        self.add_menu_action(analysis_menu, "Belge Karşılaştır (AI Diff)", self.ai_compare_docs, icon_name="tool-merge")
        self.add_menu_action(analysis_menu, "Okunabilirlik Analizi", self.ai_analyze_readability)

        # --- Help Menu ---
        help_menu = menu_bar.addMenu("Help")
        self.add_menu_action(help_menu, "Hakkında...", self.show_about_dialog, icon_name="help-about")

    def add_menu_action(self, menu, text, slot, shortcut=None, icon_name=None):
        """Helper to add an action to a menu."""
        action = QAction(text, self)
        if icon_name:
            icons_dir = os.path.join(os.path.dirname(__file__), 'icons')
            icon_path = get_icon_for_theme(f"{icon_name}.svg", self.current_theme, icons_dir)
            action.setIcon(QIcon(icon_path))
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(shortcut)
        menu.addAction(action)
        return action

    def create_toolbars(self):
        # File toolbar
        file_toolbar = self.toolbar_manager.create_toolbar("File")
        self.toolbar_manager.add_button(file_toolbar, "Open", "open", self.open_pdf)
        self.toolbar_manager.add_button(file_toolbar, "Save", "file-save", self.save_pdf)
        self.toolbar_manager.add_button(file_toolbar, "Save As", "file-save-as", self.save_pdf_as)
        self.toolbar_manager.add_button(file_toolbar, "Print", "print", self.print_pdf)

        # Print toolbar
        # print_toolbar = self.toolbar_manager.create_toolbar("Print")

        # Page toolbar
        page_toolbar = self.toolbar_manager.create_toolbar("Page")
        self.toolbar_manager.add_button(page_toolbar, "Add Page", "page-add", self.add_page)
        self.toolbar_manager.add_button(page_toolbar, "Delete Page", "page-delete", self.delete_page)
        self.toolbar_manager.add_button(page_toolbar, "Rotate Left", "page-rotate-left", self.rotate_left)
        self.toolbar_manager.add_button(page_toolbar, "Rotate Right", "page-rotate-right", self.rotate_right)
        self.toolbar_manager.add_button(page_toolbar, "Rotate 180", "page-rotate-180", self.rotate_180)

        # View toolbar
        view_toolbar = self.toolbar_manager.create_toolbar("View")
        zoom_in_button = self.toolbar_manager.add_button(view_toolbar, "Zoom In", "zoom-in", self.zoom_in)
        zoom_out_button = self.toolbar_manager.add_button(view_toolbar, "Zoom Out", "zoom-out", self.zoom_out)
        self.toolbar_manager.add_button(view_toolbar, "Zoom Fit", "zoom-fit", self.zoom_fit)
        self.toolbar_manager.add_button(view_toolbar, "Zoom Width", "zoom-width", self.zoom_width)
        
        # Navigation toolbar - Sayfa gezinme kontrolleri için ayrı bir toolbar
        navigation_toolbar = self.toolbar_manager.create_toolbar("Navigation")
        first_page_button = self.toolbar_manager.add_button(navigation_toolbar, "First Page", "go-first-page", self.first_page)
        previous_page_button = self.toolbar_manager.add_button(navigation_toolbar, "Previous Page", "go-previous", self.previous_page)

        # Add page number display/input
        self.page_label = QLabel("Page: 0 / 0")
        self.toolbar_manager.add_widget(navigation_toolbar, self.page_label)
        # Consider adding a QSpinBox or QLineEdit for direct page input later


        next_page_button = self.toolbar_manager.add_button(navigation_toolbar, "Next Page", "go-next", self.next_page)
        last_page_button = self.toolbar_manager.add_button(navigation_toolbar, "Last Page", "go-last-page", self.last_page)


        # Theme selection
        theme_combo = QComboBox()
        themes = [
            "dark_amber", "dark_blue", "dark_cyan", "dark_lightgreen", "dark_medical",
            "dark_pink", "dark_purple", "dark_red", "dark_teal", "dark_yellow",
            "light_amber", "light_blue_500", "light_blue", "light_cyan_500", "light_cyan",
            "light_lightgreen_500", "light_lightgreen", "light_orange", "light_pink_500",
            "light_pink", "light_purple_500", "light_purple", "light_red_500", "light_red",
            "light_teal_500", "light_teal", "light_yellow"
        ]
        theme_combo.addItems(themes)
        theme_combo.setCurrentText(self.current_theme)
        theme_combo.currentTextChanged.connect(self.apply_theme)
        self.toolbar_manager.add_widget(view_toolbar, theme_combo)

        # Edit toolbar
        edit_toolbar = self.toolbar_manager.create_toolbar("Edit")
        self.edit_buttons["select"] = self.toolbar_manager.add_button(edit_toolbar, "Select", "tool-select", self.select_tool, checkable=True)
        self.toolbar_manager.add_separator(edit_toolbar)
        self.edit_buttons["note"] = self.toolbar_manager.add_button(edit_toolbar, "Add Note", "edit-add-note", self.add_note, checkable=True)
        self.edit_buttons["text"] = self.toolbar_manager.add_button(edit_toolbar, "Add Text", "edit-add-text", self.add_text, checkable=True)
        self.edit_buttons["line"] = self.toolbar_manager.add_button(edit_toolbar, "Add Line", "edit-add-line", self.add_line, checkable=True)
        self.edit_buttons["highlight"] = self.toolbar_manager.add_button(edit_toolbar, "Highlight", "edit-highlight", self.highlight, checkable=True)
        self.edit_buttons["circle"] = self.toolbar_manager.add_button(edit_toolbar, "Add Circle", "edit-add-circle", self.add_circle, checkable=True)
        self.edit_buttons["stamp"] = self.toolbar_manager.add_button(edit_toolbar, "Add Stamp", "edit-add-stamp", self.add_stamp, checkable=True)
        
        self.toolbar_manager.add_separator(edit_toolbar)
        self.toolbar_manager.add_button(edit_toolbar, "Merge PDF", "tool-merge", self.merge_pdf)
        self.toolbar_manager.add_button(edit_toolbar, "Split PDF", "tool-split", self.split_pdf)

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
        if self.pdf_handler.doc:
            name = self.pdf_handler.filepath or self.pdf_handler.display_name or "Adsız"
            star = " *" if self.pdf_handler.modified else ""
            self.setWindowTitle(f"MantiPDF Editor - {name}{star}")
        else:
            self.setWindowTitle("MantiPDF Editor")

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
        self.display_page(page_index)
        self._update_window_title()

    def _maybe_save_changes(self) -> bool:
        """Asks to save unsaved changes. Returns False if the user cancelled."""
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

    def display_page(self, page_index):
        """Displays the page at the given index."""
        if self.pdf_handler.doc and 0 <= page_index < self.pdf_handler.page_count:
            self.pdf_viewer.display_page(self.pdf_handler, page_index)
            self.current_page_index = page_index
            self.thumbnail_view.select_page(page_index)
        else:
            self.pdf_viewer.clear_display()
            self.current_page_index = -1 if not self.pdf_handler.doc else 0
            self.thumbnail_view.select_page(-1)
        self.update_status_bar()

    def update_status_bar(self):
        """Updates the status bar with the current page number and modified status."""
        if self.pdf_handler.doc:
            page_num_text = f"Sayfa {self.current_page_index + 1} / {self.pdf_handler.page_count}"
            modified_text = " *" if self.pdf_handler.modified else ""
            name = self.pdf_handler.filepath or self.pdf_handler.display_name or "Adsız"
            self.status_bar.showMessage(f"{page_num_text}{modified_text} | {name}")
            self.page_label.setText(page_num_text)
        else:
            self.status_bar.showMessage("PDF yüklenmedi")
            self.page_label.setText("Sayfa: 0 / 0")
        self._update_window_title()

    def update_thumbnails(self):
        """Updates the thumbnail view with pages from the current document."""
        self.thumbnail_view.update_thumbnails(self.pdf_handler)
        self.thumbnail_view.select_page(self.current_page_index)

    def on_thumbnail_selected(self):
        """Slot connected to thumbnail selection changes."""
        selected_items = self.thumbnail_view.selectedItems()
        if selected_items:
            page_num = self.thumbnail_view.row(selected_items[0])
            if 0 <= page_num < self.pdf_handler.page_count and page_num != self.current_page_index:
                self.display_page(page_num)

    def on_page_moved(self, from_index, to_index):
        """Handles the reordering of pages from the thumbnail view."""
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

    def previous_page(self):
        """Displays the previous page."""
        if self.pdf_handler.doc and self.current_page_index > 0:
            self.display_page(self.current_page_index - 1)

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
        dialog.setWindowTitle("Print Document")
        
        # Set default print range to all pages
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintToFile, True)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        
        if dialog.exec() == QPrintDialog.DialogCode.Accepted:
            # User clicked print
            try:
                # Get selected page range
                print_range = dialog.printRange()
                from_page = dialog.fromPage()
                to_page = dialog.toPage()
                
                # Adjust for 0-based indexing in PDF handler vs 1-based in dialog
                if from_page > 0:
                    from_page -= 1
                if to_page > 0:
                    to_page -= 1
                else:
                    to_page = self.pdf_handler.page_count - 1
                
                # If no specific range is selected, print all pages
                if print_range == QPrintDialog.PrintRange.AllPages:
                    from_page = 0
                    to_page = self.pdf_handler.page_count - 1
                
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
        if painter.begin(printer):
            try:
                for i in range(from_page, to_page + 1):
                    if i > from_page:
                        printer.newPage()
                    
                    # Get the page as a pixmap
                    pixmap = self.pdf_handler.get_page_pixmap(i, scale=2.0)  # Higher resolution for printing
                    if pixmap:
                        # Calculate scaling to fit the page to the printer
                        printer_rect = printer.pageRect(QPrinter.Unit.DevicePixel)
                        pixmap_size = pixmap.size()
                        
                        # Scale pixmap to fit printer page while maintaining aspect ratio
                        scale_factor = min(printer_rect.width() / pixmap_size.width(),
                                          printer_rect.height() / pixmap_size.height())
                        
                        target_width = int(pixmap_size.width() * scale_factor)
                        target_height = int(pixmap_size.height() * scale_factor)
                        
                        # Center the pixmap on the page
                        x = (printer_rect.width() - target_width) // 2
                        y = (printer_rect.height() - target_height) // 2
                        
                        # Draw the pixmap on the printer
                        painter.drawPixmap(x, y, target_width, target_height, pixmap)
            finally:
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
            # Only the affected thumbnail needs to be re-rendered
            item = self.thumbnail_view.item(idx)
            pix = self.pdf_handler.get_page_pixmap(idx, scale=ThumbnailView.THUMB_SCALE,
                                                   dpr=self.thumbnail_view.devicePixelRatioF())
            if item is not None and pix is not None:
                item.setIcon(QIcon(pix))
        else:
            QMessageBox.warning(self, "Hata", self.pdf_handler.last_error or "Sayfa döndürülemedi.")

    def _merge_files(self, paths):
        """Appends files to the open document and refreshes the UI once."""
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

    # --- Zoom methods --- (Forward to PDFViewer)
    def zoom_in(self):
        self.pdf_viewer.zoom_in()

    def zoom_out(self):
        self.pdf_viewer.zoom_out()

    def zoom_fit(self):
        self.pdf_viewer.zoom_fit()

    def zoom_width(self):
        self.pdf_viewer.zoom_width()

    # --- Theme handling ---
    def _prepare_themed_icons(self):
        """Ensures themed SVG icons exist (only the current theme at startup: fast)."""
        try:
            from gui.svg_utils import create_themed_icons
            icons_dir = os.path.join(os.path.dirname(__file__), 'icons')
            create_themed_icons(icons_dir, themes=[self.current_theme])
        except Exception as e:
            logger.error(f"Tema bazlı SVG ikonları hazırlanırken hata oluştu: {e}")

    # _update_toolbar_icons metodu kaldırıldı ve toolbar_manager.py'deki update_button_icons metodu kullanılıyor
    
    def apply_theme(self, theme_name):
        """Applies the selected qt-material theme and updates SVG icons."""
        try:
            # Construct full path to the theme file
            qt_material_path = qt_material.__path__[0]
            theme_file_path = os.path.join(qt_material_path, 'themes', f"{theme_name}.xml")

            if os.path.exists(theme_file_path):
                apply_stylesheet(self.app, theme=theme_file_path) # Pass full path
            else:
                logger.error(f"ERROR: Theme file not found at {theme_file_path}")
                return # Don't proceed if file not found

            # Tema verilerini al ve ikon temasını ayarla
            try:
                theme_data = get_theme(theme_name)
                if theme_data and 'icon_theme' in theme_data:
                    set_icons_theme(theme_data['icon_theme'])
            except Exception as theme_error:
                logger.warning(f"Error getting theme data: {theme_error}")

            # Bu tema için renklendirilmiş SVG ikonları yoksa oluştur
            from gui.svg_utils import create_themed_icons
            create_themed_icons(os.path.join(os.path.dirname(__file__), 'icons'), themes=[theme_name])

            # Tema ayarlarını kaydet
            self.current_theme = theme_name
            self.settings.setValue("theme", theme_name)
            
            # Toolbar butonlarının ikonlarını güncelle
            self.toolbar_manager.update_button_icons(theme_name)
            
            # Arayüzü yenile
            self.style().unpolish(self)
            self.style().polish(self) 
            
        except Exception as e:
            logger.error(f"ERROR applying theme {theme_name}: {e}")

    def on_annotation_selected(self, annot_type, props):
        """Update properties bar when an annotation is selected."""
        self.properties_bar.set_current_properties(props)
        self.properties_bar.configure_for_type(annot_type)
    
    def on_annotation_deselected(self):
        """Reset properties bar when selection is cleared."""
        # Keep the bar visible but reset to select mode (minimal controls)
        self.properties_bar.configure_for_type("select")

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
        if self.ai_dock.isVisible():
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

    # --- Edit Toolbar Actions ---
    def select_tool(self):
        """Enable selection mode."""
        if self._check_doc_open():
            if self.edit_buttons["select"].isChecked():
                self.pdf_viewer.set_annotation_mode("select")
                self.status_bar.showMessage("Değiştirmek veya silmek için bir nesne seçin.")
                self._update_edit_buttons("select")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def add_note(self):
        """Enable note adding mode."""
        if self._check_doc_open():
            if self.edit_buttons["note"].isChecked():
                self.pdf_viewer.set_annotation_mode("note")
                self.status_bar.showMessage("Not eklemek için tıklayın.")
                self._update_edit_buttons("note")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def add_text(self):
        """Enable text adding mode."""
        if self._check_doc_open():
            if self.edit_buttons["text"].isChecked():
                self.pdf_viewer.set_annotation_mode("text")
                self.status_bar.showMessage("Metin eklemek için tıklayıp sürükleyin veya tıklayın.")
                self._update_edit_buttons("text")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def add_line(self):
        """Enable line adding mode."""
        if self._check_doc_open():
            if self.edit_buttons["line"].isChecked():
                self.pdf_viewer.set_annotation_mode("line")
                self.status_bar.showMessage("Çizgi eklemek için tıklayıp sürükleyin.")
                self._update_edit_buttons("line")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def highlight(self):
        """Enable highlight mode."""
        if self._check_doc_open():
            if self.edit_buttons["highlight"].isChecked():
                self.pdf_viewer.set_annotation_mode("highlight")
                self.status_bar.showMessage("Vurgulamak için metni seçin.")
                self._update_edit_buttons("highlight")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def add_circle(self):
        """Enable circle adding mode."""
        if self._check_doc_open():
            if self.edit_buttons["circle"].isChecked():
                self.pdf_viewer.set_annotation_mode("circle")
                self.status_bar.showMessage("Çember eklemek için tıklayıp sürükleyin.")
                self._update_edit_buttons("circle")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def add_stamp(self):
        """Enable stamp adding mode."""
        if self._check_doc_open():
            if self.edit_buttons["stamp"].isChecked():
                self.pdf_viewer.set_annotation_mode("stamp")
                self.status_bar.showMessage("Damga (ONAYLANDI) eklemek için tıklayın.")
                self._update_edit_buttons("stamp")
            else:
                self.pdf_viewer.set_annotation_mode(None)
                self.status_bar.showMessage("Seçim iptal edildi.")

    def _activate_tool(self, mode):
        """Menu entry point for annotation tools: toggles the toolbar button."""
        button = self.edit_buttons.get(mode)
        if button is not None:
            button.click()

    def _update_edit_buttons(self, active_mode):
        """Update the checked state of edit buttons based on the active mode."""
        self.properties_bar.configure_for_type(active_mode)
        
        # Load tool-specific properties into the properties bar
        if active_mode and active_mode != "select" and active_mode in self.pdf_viewer.tool_properties:
            self.properties_bar.set_current_properties(self.pdf_viewer.tool_properties[active_mode])
        
        for mode, button in self.edit_buttons.items():
            if mode != active_mode:
                button.blockSignals(True)
                button.setChecked(False)
                button.blockSignals(False)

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
            self._drop_overlay.setGeometry(self.central_container.rect())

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
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, lambda: self._handle_dropped_files(pdf_paths))

    def _show_drop_overlay(self, file_count: int):
        if self.pdf_handler.doc:
            text = (f"{file_count} PDF dosyası\n\nYeni belge olarak aç\nveya mevcut belgeye ekle")
        else:
            text = f"{file_count} PDF dosyası\n\nBırakın: Aç"
        self._drop_overlay.setText(text)
        self._drop_overlay.setStyleSheet(
            "background-color: rgba(0, 0, 0, 160);"
            "color: white;"
            "font-size: 20px;"
            "border: 3px dashed rgba(255,255,255,180);"
            "border-radius: 12px;"
            "padding: 20px;"
        )
        self._drop_overlay.setGeometry(self.central_container.rect())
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
            self.settings.setValue("windowState", self.saveState())
            self.settings.setValue("zoomScale", self.pdf_viewer.current_scale)
            self.settings.setValue("theme", self.current_theme)
        except Exception as e:
            logger.warning(f"Could not save settings: {e}")
        self.pdf_viewer.clear_display()
        self.pdf_handler.close_document()
        super().closeEvent(event)

    def create_status_bar(self):
        """Creates the status bar."""
        self.status_bar = self.statusBar()
        self.status_bar.showMessage("Ready")

# Example usage for testing this window directly (optional)
if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow(app)
    window.show()
    sys.exit(app.exec())
