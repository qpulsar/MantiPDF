import os
import tempfile
import logging

import fitz  # PyMuPDF
from PyQt6.QtGui import QPixmap, QImage

from core.pdf_annotations import PDFAnnotations

logger = logging.getLogger("pdf_handler")


class PDFHandler:
    """Handles PDF document loading, manipulation, and rendering.

    Notes on robustness:
    - PyMuPDF objects (Page, Annot) become invalid when pages are deleted or the
      document is re-opened. ``revision`` is incremented on every such change so
      that views can drop cached references.
    - PyMuPDF is NOT thread-safe: every method here must be called from the GUI
      thread only.
    """

    MAX_UNDO = 50
    MAX_UNDO_BYTES = 400 * 1024 * 1024

    def __init__(self):
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._password: str | None = None
        self.doc: fitz.Document | None = None
        self.filepath: str | None = None
        self.modified: bool = False
        self.annotations: PDFAnnotations | None = None
        self.display_name: str = ""     # File name shown in the UI
        self.revision: int = 0          # Bumped on structural changes / reopen
        self.last_error: str = ""       # Human readable reason of the last failure

    # ------------------------------------------------------------------ helpers
    def _bump(self):
        self.revision += 1

    def _set_error(self, msg: str):
        self.last_error = msg
        logger.error(msg)

    @staticmethod
    def _open_as_pdf(path: str, password: str | None = None) -> fitz.Document:
        """Opens any file PyMuPDF understands and returns it as a PDF document.

        Raises ValueError with a readable message on failure.
        """
        if not os.path.isfile(path):
            raise ValueError(f"Dosya bulunamadı: {path}")
        src = fitz.open(path)
        try:
            if src.needs_pass:
                if not password or not src.authenticate(password):
                    raise PermissionError("Bu PDF parola korumalı.")
            if src.page_count == 0:
                raise ValueError("Belgede hiç sayfa yok.")
            if src.is_pdf:
                return src
            # Images / XPS / EPUB etc. -> convert to PDF in memory
            pdf_bytes = src.convert_to_pdf()
            src.close()
            return fitz.open("pdf", pdf_bytes)
        except Exception:
            try:
                src.close()
            except Exception:
                pass
            raise

    @staticmethod
    def needs_password(path: str) -> bool:
        """Returns True if the file is an encrypted PDF that requires a password."""
        try:
            with fitz.open(path) as d:
                return bool(d.needs_pass)
        except Exception:
            return False

    # ------------------------------------------------------------ open / close
    def open_document(self, filepath: str, password: str | None = None) -> bool:
        """Opens a PDF document. The currently open document is only closed
        after the new one was opened successfully, so a failed open never leaves
        the application in a half-closed state."""
        self.last_error = ""
        try:
            new_doc = self._open_as_pdf(filepath, password)
        except PermissionError as e:
            self._set_error(str(e))
            return False
        except Exception as e:
            self._set_error(f"PDF açılamadı ({os.path.basename(filepath)}): {e}")
            return False

        self.close_document()
        self.doc = new_doc
        self._password = password
        abs_path = os.path.abspath(filepath)
        self.display_name = os.path.basename(abs_path)
        # Non-PDF sources (images etc.) are converted; never overwrite the
        # original file with PDF bytes -> force "Save As".
        self.filepath = abs_path if abs_path.lower().endswith(".pdf") else None
        self.modified = self.filepath is None
        self.annotations = PDFAnnotations(self)
        self._bump()
        return True

    def close_document(self):
        """Closes the currently open PDF document."""
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception as e:
                logger.error(f"Error closing PDF {self.filepath}: {e}")
        self.doc = None
        self.filepath = None
        self.display_name = ""
        self.annotations = None
        self.modified = False
        self._password = None
        self._clear_history()
        self._bump()

    @property
    def page_count(self) -> int:
        try:
            return self.doc.page_count if self.doc else 0
        except Exception:
            return 0

    def is_valid_page(self, page_num: int) -> bool:
        return self.doc is not None and isinstance(page_num, int) and 0 <= page_num < self.page_count

    def get_page(self, page_num: int) -> fitz.Page | None:
        if not self.is_valid_page(page_num):
            return None
        try:
            return self.doc.load_page(page_num)
        except Exception as e:
            logger.error(f"Error loading page {page_num}: {e}")
            return None

    # ---------------------------------------------------------------- rendering
    @staticmethod
    def fitz_pixmap_to_qimage(pix: fitz.Pixmap) -> QImage:
        """Converts a fitz.Pixmap into a QImage that OWNS its pixel data.

        QImage(bytes, ...) does not copy the buffer; if the Python bytes object
        is garbage collected the QImage points to freed memory (hard crash).
        Calling .copy() detaches the image from the Python buffer.
        """
        if pix.alpha:
            fmt = QImage.Format.Format_RGBA8888
        else:
            fmt = QImage.Format.Format_RGB888
        samples = pix.samples  # keep a reference while QImage is built
        img = QImage(samples, pix.width, pix.height, pix.stride, fmt)
        return img.copy()

    def get_page_pixmap(self, page_num: int, scale: float = 1.0, rotation: int = 0,
                        dpr: float = 1.0) -> QPixmap | None:
        """Renders a page to a QPixmap.

        PyMuPDF already applies the page's /Rotate value when rendering, so no
        extra rotation matrix must be added (doing so rotated pages twice).
        ``rotation`` is an optional *additional* view rotation.
        ``dpr`` (device pixel ratio) renders extra pixels for HiDPI screens;
        the returned pixmap keeps the logical size ``page size * scale``.
        """
        page = self.get_page(page_num)
        if page is None:
            return None
        try:
            scale = max(0.05, min(float(scale), 10.0))
            dpr = max(1.0, min(float(dpr or 1.0), 4.0))
            render = scale * dpr
            matrix = fitz.Matrix(render, render)
            if rotation:
                matrix = matrix.prerotate(rotation)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            if pix.colorspace and pix.colorspace.n != 3:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            qpix = QPixmap.fromImage(self.fitz_pixmap_to_qimage(pix))
            if dpr != 1.0:
                qpix.setDevicePixelRatio(dpr)
            return qpix
        except Exception as e:
            logger.error(f"Error getting pixmap for page {page_num}: {e}")
            return None

    def render_clip(self, page_num: int, scale: float, dpr: float, clip) -> QPixmap | None:
        """Renders only ``clip`` (visible page coordinates, points)."""
        page = self.get_page(page_num)
        if page is None:
            return None
        try:
            f = scale * dpr
            pix = page.get_pixmap(matrix=fitz.Matrix(f, f), clip=fitz.Rect(clip), alpha=False)
            qpix = QPixmap.fromImage(self.fitz_pixmap_to_qimage(pix))
            qpix.setDevicePixelRatio(dpr)
            return qpix
        except Exception as e:
            logger.error(f"Error rendering part of page {page_num}: {e}")
            return None

    # -------------------------------------------------------------------- save
    def save_document(self, filepath: str | None = None) -> bool:
        """Saves the document. If filepath is None, saves to the original path.

        The document is always written to a temporary file in the target
        directory first and then atomically moved into place, so a failure
        (disk full, permission, crash) never corrupts the original file.
        """
        self.last_error = ""
        if not self.doc:
            self._set_error("Kaydedilecek açık belge yok.")
            return False
        if self.page_count == 0:
            self._set_error("Sayfası olmayan bir PDF kaydedilemez.")
            return False

        save_path = os.path.abspath(filepath) if filepath else self.filepath
        if not save_path:
            self._set_error("Kayıt yolu belirtilmedi.")
            return False

        if filepath is None and not self.modified:
            return True

        target_dir = os.path.dirname(save_path) or "."
        same_file = self.filepath is not None and os.path.normcase(save_path) == os.path.normcase(self.filepath)

        fd, temp_path = tempfile.mkstemp(suffix=".pdf", prefix=".mantipdf-", dir=target_dir)
        os.close(fd)
        try:
            # KEEP: PyMuPDF would otherwise silently drop the password protection
            self.doc.save(temp_path, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        except Exception as e:
            self._safe_remove(temp_path)
            self._set_error(f"Belge kaydedilemedi: {e}")
            return False

        if not same_file:
            try:
                os.replace(temp_path, save_path)
            except Exception as e:
                self._safe_remove(temp_path)
                self._set_error(f"Dosya yazılamadı ({save_path}): {e}")
                return False
            # Continue working on the newly saved file.
            self.filepath = save_path
            self.display_name = os.path.basename(save_path)
            self._mark_saved()
            return True

        # Saving over the currently open file: the source file must be closed
        # first (Windows keeps it locked), then replaced and re-opened.
        try:
            self.doc.close()
        except Exception:
            pass
        self.doc = None
        self.annotations = None
        self._bump()

        try:
            os.replace(temp_path, save_path)
        except Exception as replace_error:
            # Original file is untouched. Re-open the edited copy from memory so
            # the user's changes are not lost and they can "Save As" elsewhere.
            try:
                with open(temp_path, "rb") as f:
                    data = f.read()
                self.doc = fitz.open("pdf", data)
                if self.doc.needs_pass:
                    self.doc.authenticate(self._password or "")
                self.annotations = PDFAnnotations(self)
                self.modified = True
            except Exception as e:
                self.doc = None
                self.filepath = None
                logger.error(f"Recovery after failed save failed: {e}")
            finally:
                self._safe_remove(temp_path)
            self._set_error(f"Dosya yazılamadı ({save_path}): {replace_error}. "
                            "Değişiklikleriniz korunuyor; 'Farklı Kaydet' ile başka bir yere kaydedebilirsiniz.")
            return False

        try:
            self.doc = fitz.open(save_path)
            if self.doc.needs_pass:
                self.doc.authenticate(self._password or "")
            self.annotations = PDFAnnotations(self)
        except Exception as e:
            self.doc = None
            self.filepath = None
            self._set_error(f"Kaydedilen dosya yeniden açılamadı: {e}")
            return False

        self._mark_saved()
        return True

    def _mark_saved(self):
        self.modified = False
        for state in self._undo + self._redo:
            state["modified"] = True

    @staticmethod
    def _safe_remove(path: str):
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    # ----------------------------------------------------------- page editing
    def rotate_page(self, page_num: int, angle: int) -> bool:
        """Rotates a page by 90 (clockwise), 180 or 270 (counter-clockwise)."""
        if not self.is_valid_page(page_num):
            return False
        if angle not in (90, 180, 270):
            logger.warning(f"Invalid rotation angle: {angle}")
            return False
        try:
            self._checkpoint("Sayfa döndürme", page_num)
            page = self.doc[page_num]
            page.set_rotation((page.rotation + angle) % 360)
            self.modified = True
            self._bump()
            return True
        except Exception as e:
            self._set_error(f"Sayfa döndürülemedi: {e}")
            return False

    def move_page(self, from_index: int, to_index: int) -> bool:
        """Moves a page so that it ends up at ``to_index``.

        fitz.Document.move_page(pno, to) inserts *before* ``to``; moving a page
        forward therefore needs ``to_index + 1`` (or -1 for the end).
        """
        count = self.page_count
        if not self.doc or not (0 <= from_index < count) or not (0 <= to_index < count):
            return False
        if from_index == to_index:
            return True
        try:
            if to_index > from_index:
                target = -1 if to_index == count - 1 else to_index + 1
            else:
                target = to_index
            self._checkpoint("Sayfa taşıma", from_index)
            self.doc.move_page(from_index, target)
            self.modified = True
            self._bump()
            return True
        except Exception as e:
            self._set_error(f"Sayfa taşınamadı: {e}")
            return False

    def add_blank_page(self, width: float | None = None, height: float | None = None, index: int = -1) -> bool:
        """Adds a blank page (same size as the neighbour page, A4 otherwise)."""
        if not self.doc:
            return False
        try:
            count = self.page_count
            if index is None or index < 0 or index > count:
                index = count
            if width is None or height is None:
                ref = self.get_page(min(max(index - 1, 0), count - 1)) if count else None
                if ref is not None:
                    width, height = ref.rect.width, ref.rect.height
                else:
                    width, height = 595, 842
            self._checkpoint("Boş sayfa ekleme", max(index - 1, 0))
            self.doc.new_page(pno=index if index < count else -1, width=width, height=height)
            self.modified = True
            self._bump()
            return True
        except Exception as e:
            self._set_error(f"Boş sayfa eklenemedi: {e}")
            return False

    def delete_page(self, page_num: int) -> bool:
        """Deletes a page. The last remaining page cannot be deleted because a
        PDF without pages cannot be saved."""
        if not self.is_valid_page(page_num):
            return False
        if self.page_count <= 1:
            self._set_error("Belgedeki son sayfa silinemez.")
            return False
        try:
            self._checkpoint("Sayfa silme", page_num)
            self.doc.delete_page(page_num)
            self.modified = True
            self._bump()
            return True
        except Exception as e:
            self._set_error(f"Sayfa silinemedi: {e}")
            return False

    # -------------------------------------------------------------- merge/split
    def merge_document(self, other_pdf_path: str, password: str | None = None, undoable: bool = True) -> bool:
        """Appends another document (PDF, or any format PyMuPDF can convert) to the current one."""
        self.last_error = ""
        if not self.doc:
            self._set_error("Birleştirme için önce bir belge açılmalı.")
            return False
        try:
            other = self._open_as_pdf(other_pdf_path, password)
        except Exception as e:
            self._set_error(f"{os.path.basename(other_pdf_path)}: {e}")
            return False
        try:
            if undoable:
                self._checkpoint("Belge birleştirme", None)
            self.doc.insert_pdf(other)
            self.modified = True
            self._bump()
            logger.info(f"Merged {other_pdf_path} into {self.filepath}")
            return True
        except Exception as e:
            self._set_error(f"{os.path.basename(other_pdf_path)} birleştirilemedi: {e}")
            return False
        finally:
            try:
                other.close()
            except Exception:
                pass

    def merge_documents(self, paths: list[str]) -> tuple[int, list[str]]:
        """Merges many files. Returns (success_count, [error messages])."""
        ok, errors = 0, []
        if self.doc and paths:
            self._checkpoint("Belge birleştirme", None)      # one undo step for all files
        for path in paths:
            if self.merge_document(path, undoable=False):
                ok += 1
            else:
                errors.append(self.last_error or os.path.basename(path))
        if not ok and self._undo and self.doc and paths:
            self._undo.pop()
        return ok, errors

    def split_pdf(self, output_dir: str, split_all: bool, page_ranges: list[tuple[int, int]] | None) -> list[str]:
        """Splits the current PDF. Returns the list of created files."""
        self.last_error = ""
        if not self.doc:
            self._set_error("Bölünecek açık belge yok.")
            return []
        if not output_dir or not os.path.isdir(output_dir):
            self._set_error(f"Çıktı dizini bulunamadı: {output_dir}")
            return []

        base = os.path.splitext(self.display_name or "belge")[0]
        count = self.page_count

        if split_all:
            jobs = [(i, i) for i in range(count)]
        else:
            jobs = []
            for start, end in (page_ranges or []):
                start, end = max(0, start), min(count - 1, end)
                if start <= end:
                    jobs.append((start, end))
        if not jobs:
            self._set_error("Geçerli sayfa aralığı yok.")
            return []

        created, errors = [], []
        for start, end in jobs:
            desc = f"page_{start + 1}" if start == end else f"pages_{start + 1}-{end + 1}"
            out = os.path.join(output_dir, f"{base}_{desc}.pdf")
            new_doc = fitz.open()
            try:
                new_doc.insert_pdf(self.doc, from_page=start, to_page=end)
                new_doc.save(out, garbage=3, deflate=True)
                created.append(out)
            except Exception as e:
                errors.append(f"{os.path.basename(out)}: {e}")
                logger.error(f"Split error for {out}: {e}")
            finally:
                new_doc.close()
        if errors:
            self.last_error = "\n".join(errors)
        return created

    # ------------------------------------------------------------------ export
    def extract_text(self, page_num: int) -> str | None:
        page = self.get_page(page_num)
        if page is None:
            return None
        try:
            return page.get_text()
        except Exception as e:
            logger.error(f"Error extracting text from page {page_num}: {e}")
            return None

    def get_text_range(self, start: int = 0, max_pages: int | None = None) -> str:
        """Returns concatenated text of pages [start, start+max_pages)."""
        if not self.doc:
            return ""
        end = self.page_count if max_pages is None else min(self.page_count, start + max_pages)
        parts = []
        for i in range(max(0, start), end):
            t = self.extract_text(i)
            if t:
                parts.append(t)
        return "\n".join(parts)

    def get_all_page_texts(self) -> list[str]:
        """Returns the text of every page (for background indexing)."""
        return [self.extract_text(i) or "" for i in range(self.page_count)]

    def save_page_as_image(self, page_num: int, filepath: str, dpi: int = 300, image_format: str = "png") -> bool:
        page = self.get_page(page_num)
        if page is None:
            return False
        try:
            zoom = dpi / 72
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(filepath)
            return True
        except Exception as e:
            self._set_error(f"Sayfa görsel olarak kaydedilemedi: {e}")
            return False

    # ------------------------------------------------------------- annotations
    def list_annotations(self, pno: int) -> list[dict]:
        return self.annotations.list(pno) if self.annotations else []

    def edit(self, label: str, fn, *args, page: int | None = None):
        """Runs a document-changing callable as one undoable step.

        Returns its result, or None when it failed (``last_error`` is set and
        the document is rolled back to the state before the call).
        """
        if not self.doc:
            return None
        self.last_error = ""
        self._checkpoint(label, page)
        try:
            result = fn(*args)
        except Exception as e:
            logger.exception(f"Edit failed: {label}")
            state = self._undo.pop()
            self._restore(state)
            self._set_error(f"{label} yapılamadı: {e}")
            return None
        self.modified = True
        return result

    # --------------------------------------------------------------- undo/redo
    def _snapshot(self, label, page) -> dict:
        data = self.doc.tobytes(encryption=fitz.PDF_ENCRYPT_KEEP)
        return {"data": data, "label": label, "page": page, "modified": self.modified}

    def _checkpoint(self, label: str, page: int | None = None):
        """Stores the current document so that the next change can be undone."""
        self._undo.append(self._snapshot(label, page))
        self._redo.clear()
        while len(self._undo) > 1 and (len(self._undo) > self.MAX_UNDO or
                                       sum(len(s["data"]) for s in self._undo) > self.MAX_UNDO_BYTES):
            self._undo.pop(0)

    def _restore(self, state):
        doc = fitz.open("pdf", state["data"])
        if doc.needs_pass:
            doc.authenticate(self._password or "")
        old, self.doc = self.doc, doc
        self.annotations = PDFAnnotations(self)
        self.modified = state["modified"]
        self._bump()
        try:
            old.close()
        except Exception:
            pass

    def _step(self, source, target):
        if not self.doc or not source:
            return None
        state = source.pop()
        target.append(self._snapshot(state["label"], state["page"]))
        self._restore(state)
        return state

    def undo(self) -> dict | None:
        """Reverts the last change; returns {'label', 'page'} or None."""
        return self._step(self._undo, self._redo)

    def redo(self) -> dict | None:
        return self._step(self._redo, self._undo)

    @property
    def undo_label(self) -> str:
        return self._undo[-1]["label"] if self._undo else ""

    @property
    def redo_label(self) -> str:
        return self._redo[-1]["label"] if self._redo else ""

    def _clear_history(self):
        self._undo.clear()
        self._redo.clear()
