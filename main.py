import sys
import os
import logging
import logging.handlers
import traceback
import threading
import faulthandler

from PyQt6.QtWidgets import QApplication, QSplashScreen, QMessageBox
from PyQt6.QtGui import QPixmap
from PyQt6.QtCore import QSettings, QTimer, Qt, QStandardPaths, QEvent

APP_NAME = "MantiPDF"

logger = logging.getLogger("main")


def resource_path(*parts):
    """Absolute path to a bundled resource (works from source and PyInstaller)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def log_dir():
    """Platform specific, writable log directory."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".mantipdf")
    path = os.path.join(base, "logs")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        path = os.path.join(os.path.expanduser("~"), ".mantipdf", "logs")
        os.makedirs(path, exist_ok=True)
    return path


_fault_log_file = None  # must stay open for faulthandler


def setup_logging():
    """Console + rotating file log; native crashes are dumped by faulthandler."""
    global _fault_log_file
    fmt = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    console.setFormatter(fmt)
    root.addHandler(console)

    try:
        directory = log_dir()
        file_handler = logging.handlers.RotatingFileHandler(
            os.path.join(directory, "mantipdf.log"), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)

        _fault_log_file = open(os.path.join(directory, "crash.log"), "a", encoding="utf-8")
        faulthandler.enable(file=_fault_log_file, all_threads=True)
    except Exception as e:  # logging must never prevent start-up
        logger.warning(f"File logging unavailable: {e}")
        try:
            faulthandler.enable()
        except Exception:
            pass

    # Third-party libraries are very chatty
    for noisy in ("httpx", "httpcore", "urllib3", "openai", "anthropic", "qt_material", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


_showing_error = False


def install_exception_hooks():
    """PyQt6 aborts the whole process (qFatal) when a Python exception escapes
    a Qt callback and the default sys.excepthook is in place. Installing our
    own hook keeps the application alive, logs the error and informs the user.
    """
    def handle(exc_type, exc_value, exc_tb):
        global _showing_error
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logging.getLogger("unhandled").error("Unhandled exception:\n%s", text)
        app = QApplication.instance()
        if app is None or _showing_error or threading.current_thread() is not threading.main_thread():
            return
        _showing_error = True
        try:
            box = QMessageBox(QMessageBox.Icon.Warning, "Beklenmeyen Hata",
                              "Beklenmeyen bir hata oluştu, ancak uygulama çalışmaya devam ediyor.\n"
                              "Lütfen çalışmanızı kaydedin.\n\n"
                              f"{exc_type.__name__}: {exc_value}")
            box.setDetailedText(text)
            box.exec()
        except Exception:
            pass
        finally:
            _showing_error = False

    sys.excepthook = handle

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        logging.getLogger("unhandled").error("Unhandled exception in thread %s:\n%s",
                                             getattr(args.thread, "name", "?"), text)

    threading.excepthook = thread_hook


class MantiApplication(QApplication):
    """QApplication that also handles macOS "open with" (QFileOpenEvent)."""

    def __init__(self, argv):
        super().__init__(argv)
        self.main_window = None
        self.pending_files = []

    def event(self, event):
        if event.type() == QEvent.Type.FileOpen:
            path = event.file()
            if path:
                if self.main_window is not None:
                    QTimer.singleShot(0, lambda p=path: self.main_window._open_file(p))
                else:
                    self.pending_files.append(path)
            return True
        return super().event(event)


def apply_initial_theme(app, theme_name):
    try:
        import qt_material
        from qt_material import apply_stylesheet, set_icons_theme, get_theme
        theme_file_path = os.path.join(qt_material.__path__[0], 'themes', f"{theme_name}.xml")
        if not os.path.exists(theme_file_path):
            theme_name = "dark_teal"
            theme_file_path = os.path.join(qt_material.__path__[0], 'themes', f"{theme_name}.xml")
        apply_stylesheet(app, theme=theme_file_path)
        theme_data = get_theme(theme_name)
        if theme_data and 'icon_theme' in theme_data:
            set_icons_theme(theme_data['icon_theme'])
    except Exception as e:
        logger.error(f"Could not apply theme {theme_name}: {e}")


def main():
    """Main function to run the MantiPDF application."""
    # Consistent organisation/app names -> correct per-OS settings & data paths
    QApplication.setOrganizationName(APP_NAME)
    QApplication.setApplicationName(APP_NAME)

    app = MantiApplication(sys.argv)
    setup_logging()
    install_exception_hooks()

    try:
        import fitz
        fitz.TOOLS.mupdf_display_errors(False)  # MuPDF warnings go to our log instead
    except Exception:
        pass

    splash = None
    splash_path = resource_path("resources", "splash.png")
    if os.path.exists(splash_path):
        pixmap = QPixmap(splash_path)
        if not pixmap.isNull():
            pixmap = pixmap.scaled(500, 500, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            splash = QSplashScreen(pixmap)
            splash.show()
            app.processEvents()

    def splash_msg(text):
        if splash:
            splash.showMessage(text, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignCenter,
                               Qt.GlobalColor.white)
            app.processEvents()

    splash_msg("Başlatılıyor...")
    settings = QSettings("MantiPDF", "Editor")
    initial_theme = settings.value("theme", "dark_teal") or "dark_teal"
    splash_msg(f"Tema yükleniyor: {initial_theme}")
    apply_initial_theme(app, initial_theme)

    splash_msg("Ana pencere hazırlanıyor...")
    from gui.main_window import MainWindow
    window = MainWindow(app)
    app.main_window = window

    # Files passed on the command line (Windows/Linux "Open with", drag onto icon)
    files = [a for a in sys.argv[1:] if os.path.isfile(a)] + app.pending_files

    def show_main_window():
        if splash:
            splash.finish(window)
        window.show()
        if files:
            window._open_file(files[0], ask_save=False)
            if len(files) > 1:
                window._merge_files(files[1:])

    QTimer.singleShot(800 if splash else 0, show_main_window)
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
