"""Annotation engine.

Annotations are described by plain ``spec`` dictionaries, never by live
PyMuPDF objects, so nothing the GUI holds can become stale.

Coordinates are *unrotated* PDF page coordinates (the space PyMuPDF uses for
every annotation call); the viewer converts to and from the visible page.

Spec keys (only the relevant ones are present):
    xref, kind, rect, points, strokes, quads, stroke, fill, width, opacity,
    arrow, text, font, size, bold, align
"""
import copy
import html
import json
import logging
import re
from datetime import datetime

import fitz

logger = logging.getLogger("pdf_annotations")

META_KEY = "MantiPDF"          # private key that keeps the exact text style

NOTE_SIZE = 18
BOX_KINDS = ("rect", "ellipse", "text", "stamp")
VERTEX_KINDS = ("line", "polyline", "polygon", "ink")
MARKUP_KINDS = ("highlight", "underline", "strikeout", "squiggly")

KIND_LABELS = {
    "rect": "Dikdörtgen", "ellipse": "Elips", "text": "Metin", "stamp": "Damga",
    "line": "Çizgi", "polyline": "Çoklu çizgi", "polygon": "Çokgen", "ink": "Serbest çizim",
    "highlight": "Vurgu", "underline": "Altı çizili", "strikeout": "Üstü çizili",
    "squiggly": "Dalgalı çizgi", "note": "Not", "other": "Nesne",
}

_TYPE_TO_KIND = {0: "note", 2: "text", 3: "line", 4: "rect", 5: "ellipse", 6: "polygon",
                 7: "polyline", 8: "highlight", 9: "underline", 10: "squiggly",
                 11: "strikeout", 15: "ink"}

FONT_FAMILIES = {"sans": "sans-serif", "serif": "serif", "mono": "monospace"}
_ALIGN = ("left", "center", "right")


# ------------------------------------------------------------------ geometry
def bounds(spec) -> fitz.Rect:
    """Geometric bounds (without line width)."""
    pts = [p for s in spec["strokes"] for p in s] if spec["kind"] == "ink" else spec.get("points")
    if not pts:
        return fitz.Rect(spec["rect"])
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return fitz.Rect(min(xs), min(ys), max(xs), max(ys))


def _map_points(spec, fn):
    out = copy.deepcopy(spec)
    if "points" in out:
        out["points"] = [fn(*p) for p in out["points"]]
    if "strokes" in out:
        out["strokes"] = [[fn(*p) for p in s] for s in out["strokes"]]
    r = out["rect"]
    out["rect"] = [*fn(r[0], r[1]), *fn(r[2], r[3])]
    return out


def translated(spec, dx, dy):
    return _map_points(spec, lambda x, y: (x + dx, y + dy))


def resized(spec, new_rect):
    """Maps the spec from its current bounds onto ``new_rect``."""
    old, new = bounds(spec), fitz.Rect(new_rect)
    sx = new.width / old.width if old.width > 0.01 else 1
    sy = new.height / old.height if old.height > 0.01 else 1
    out = _map_points(spec, lambda x, y: (new.x0 + (x - old.x0) * sx, new.y0 + (y - old.y0) * sy))
    if spec["kind"] in BOX_KINDS:
        out["rect"] = list(new)
    return out


def is_movable(spec):
    return spec["kind"] not in MARKUP_KINDS and not spec.get("locked")


def is_resizable(spec):
    return spec["kind"] in BOX_KINDS + VERTEX_KINDS and not spec.get("locked")


# ---------------------------------------------------------------------- text
TEXT_PAD = 3


def _text_html(spec, pad_top=TEXT_PAD):
    lines = [re.sub(r" (?= )", "&#160;", html.escape(line)) for line in spec.get("text", "").split("\n")]
    body = "<br/>".join(line or "&#160;" for line in lines)
    if spec.get("bold"):
        body = f"<b>{body}</b>"
    return (f'<div style="padding-top:{pad_top:g}px;padding-bottom:{TEXT_PAD}px;'
            f'padding-left:{TEXT_PAD}px;padding-right:{TEXT_PAD}px">{body}</div>')


def _text_css(spec):
    r, g, b = (round(c * 255) for c in (spec.get("stroke") or (0, 0, 0)))
    return (f"font-family:{FONT_FAMILIES.get(spec.get('font'), 'sans-serif')};"
            f"font-size:{spec.get('size', 12):g}px;color:#{r:02x}{g:02x}{b:02x};"
            f"text-align:{_ALIGN[spec.get('align', 0)]};")


def text_height(spec, width) -> float:
    """Height needed to show the text of ``spec`` at the given width."""
    story = fitz.Story(f'<div style="{_text_css(spec)}">{_text_html(spec)}</div>')
    _, filled = story.place(fitz.Rect(0, 0, max(width, 5), 100000))
    return fitz.Rect(filled).height


def stamp_size(spec):
    """Natural (width, height) of a stamp."""
    font = fitz.Font("hebo")
    width = max(font.text_length(t, spec["size"]) for t in spec["text"].split("\n"))
    return width + spec["size"] * 1.2, spec["size"] * (1.2 * (spec["text"].count("\n") + 1) + .5)


class PDFAnnotations:
    """Reads and writes annotations of the document held by a PDFHandler."""

    def __init__(self, pdf_handler):
        self.pdf_handler = pdf_handler

    # --------------------------------------------------------------- reading
    def _page(self, pno):
        page = self.pdf_handler.get_page(pno)
        if page is None:
            raise ValueError(f"Geçersiz sayfa: {pno}")
        return page

    @staticmethod
    def _find(page, xref):
        for annot in page.annots():
            if annot.xref == xref:
                return annot
        return None

    def list(self, pno) -> list[dict]:
        """All annotations of a page, bottom to top."""
        page = self.pdf_handler.get_page(pno)
        if page is None:
            return []
        out = []
        for annot in page.annots():
            try:
                if annot.type[0] in (16, 19):          # Popup / Widget
                    continue
                out.append(self._read(page, annot))
            except Exception as e:
                logger.warning(f"Unreadable annotation on page {pno}: {e}")
        return out

    def _read(self, page, annot) -> dict:
        doc = page.parent
        kind = _TYPE_TO_KIND.get(annot.type[0], "other")
        colors = annot.colors or {}
        rgb = self._rgb
        border = annot.border or {}
        width = border.get("width")
        opacity = annot.opacity
        info = annot.info
        spec = {
            "xref": annot.xref, "kind": kind, "rect": list(annot.rect),
            "stroke": rgb(colors.get("stroke")), "fill": rgb(colors.get("fill")),
            "width": float(width) if width is not None and width >= 0 else 1.0,
            "opacity": opacity if opacity is not None and 0 <= opacity <= 1 else 1.0,
            "text": info.get("content") or "", "author": info.get("title") or "",
            "locked": bool(annot.flags & (fitz.PDF_ANNOT_IS_LOCKED | fitz.PDF_ANNOT_IS_READ_ONLY)),
        }
        verts = annot.vertices
        if kind in ("line", "polyline", "polygon"):
            spec["points"] = [tuple(v) for v in verts or []]
            if len(spec["points"]) < 2:
                spec["kind"] = "other"
                spec.pop("points")
            ends = annot.line_ends or (0, 0)
            spec["arrow"] = {(False, False): "none", (True, False): "start",
                             (False, True): "end", (True, True): "both"}[(ends[0] != 0, ends[1] != 0)]
        elif kind == "ink":
            spec["strokes"] = [[tuple(p) for p in s] for s in verts or [] if s]
            if not spec["strokes"]:
                spec["kind"] = "other"
        elif kind in MARKUP_KINDS:
            spec["quads"] = [tuple(v) for v in verts or []]
        elif kind in ("rect", "ellipse"):
            spec["rect"] = list(self._inner_rect(doc, annot, spec["width"]))
        elif kind == "text":
            self._read_text_style(doc, annot, spec)
        return spec

    @staticmethod
    def _rgb(c):
        if not c:
            return None
        c = [min(1.0, max(0.0, float(x))) for x in c]
        if len(c) == 1:
            return (c[0],) * 3
        if len(c) == 4:
            return tuple((1 - v) * (1 - c[3]) for v in c[:3])
        return tuple(c[:3])

    @staticmethod
    def _inner_rect(doc, annot, width):
        """The shape's own rectangle: /Rect minus /RD (or half the border)."""
        d = [width / 2] * 4
        t, v = doc.xref_get_key(annot.xref, "RD")
        if t == "array":
            nums = [float(n) for n in re.findall(r"-?[\d.]+", v)]
            if len(nums) == 4:
                d = nums
        r = annot.rect
        # /RD is left, bottom, right, top in PDF space (y pointing up)
        inner = fitz.Rect(r.x0 + d[0], r.y0 + d[3], r.x1 - d[2], r.y1 - d[1])
        return inner if inner.width > 0 and inner.height > 0 else r

    def _read_text_style(self, doc, annot, spec):
        t, raw = doc.xref_get_key(annot.xref, META_KEY)
        if t == "string":
            try:
                meta = json.loads(raw)
                spec.update({k: meta[k] for k in ("text", "font", "size", "bold", "align", "arrow") if k in meta})
                spec["kind"] = "stamp" if meta.get("kind") == "stamp" else "text"
                for k in ("stroke", "fill"):
                    spec[k] = tuple(meta[k]) if meta.get(k) else None
                spec["width"] = meta.get("width") or 0
                if spec["kind"] == "stamp" and spec["width"]:
                    d = spec["width"] / 2           # the frame is drawn outside the box
                    r = annot.rect
                    spec["rect"] = [r.x0 + d, r.y0 + d, r.x1 - d, r.y1 - d]
                return
            except (ValueError, TypeError, KeyError):
                pass
        # Written by another application: derive what we can from DA / DS
        da = doc.xref_get_key(annot.xref, "DA")[1] or ""
        ds = doc.xref_get_key(annot.xref, "DS")[1] or ""
        size = re.search(r"([\d.]+)\s+Tf", da) or re.search(r"font-size:\s*([\d.]+)", ds)
        size = float(size.group(1)) if size else 12.0
        col = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da)
        low = (da + ds).lower()
        spec["fill"] = spec["stroke"] or spec["fill"]     # /C is the background of FreeText
        spec["stroke"] = tuple(float(x) for x in col.groups()) if col else (0.0, 0.0, 0.0)
        spec.update(size=size or 12.0, bold="bold" in low,
                    font="mono" if "cour" in low else "serif" if "tim" in low or "serif;" in low and "sans" not in low else "sans",
                    align=0, foreign=True)
        if not spec["text"]:
            spec["text"] = annot.get_text().strip()

    # --------------------------------------------------------------- writing
    def create(self, pno, spec, index=None) -> int:
        """Creates an annotation from ``spec`` and returns its xref."""
        page = self._page(pno)
        kind = spec["kind"]
        stroke = spec.get("stroke") or (0, 0, 0)
        fill = spec.get("fill")
        width = spec.get("width", 1)

        if kind in ("text", "stamp"):
            annot = self._create_text(page, spec)
        elif kind == "note":
            r = fitz.Rect(spec["rect"])
            annot = page.add_text_annot(r.tl, spec.get("text", ""), icon="Comment")
            annot.set_colors(stroke=stroke)
        elif kind in MARKUP_KINDS:
            q = spec["quads"]
            quads = [fitz.Quad(*q[i:i + 4]) for i in range(0, len(q), 4)]
            annot = getattr(page, f"add_{kind}_annot")(quads)
            annot.set_colors(stroke=stroke)
        else:
            if kind == "rect":
                annot = page.add_rect_annot(fitz.Rect(spec["rect"]))
            elif kind == "ellipse":
                annot = page.add_circle_annot(fitz.Rect(spec["rect"]))
            elif kind == "line":
                annot = page.add_line_annot(fitz.Point(spec["points"][0]), fitz.Point(spec["points"][-1]))
            elif kind == "polyline":
                annot = page.add_polyline_annot(spec["points"])
            elif kind == "polygon":
                annot = page.add_polygon_annot(spec["points"])
            elif kind == "ink":
                annot = page.add_ink_annot(spec["strokes"])
            else:
                raise ValueError(f"Desteklenmeyen nesne türü: {kind}")
            annot.set_border(width=width)
            if kind in ("line", "polyline"):
                arrow = spec.get("arrow", "none")
                closed = fitz.PDF_ANNOT_LE_CLOSED_ARROW
                annot.set_line_ends(closed if arrow in ("start", "both") else 0,
                                    closed if arrow in ("end", "both") else 0)
                fill = stroke if arrow != "none" else None      # solid arrow heads
            if kind == "ink":
                fill = None
            annot.set_colors(stroke=stroke, **({"fill": fill} if fill else {}))

        if kind not in ("text", "stamp"):
            text = spec.get("text", "")
            author = spec.get("author") or "MantıPDF"
            annot.set_info(content=text, title=author,
                           modDate=datetime.now().strftime("D:%Y%m%d%H%M%S"))
            if spec.get("opacity", 1) < 1:
                annot.set_opacity(spec["opacity"])
            annot.update()
            if kind in ("rect", "ellipse"):
                # update() stores the new line width; only then set_rect() puts
                # the shape where it was drawn. Without it thick shapes shrink.
                annot.set_rect(fitz.Rect(spec["rect"]))
                annot.update()
            elif kind == "note":
                # "No rotate" would place the icon elsewhere on rotated pages
                annot.set_flags(annot.flags & ~fitz.PDF_ANNOT_IS_NO_ROTATE)
                annot.set_rect(fitz.Rect(r.x0, r.y0, r.x0 + NOTE_SIZE, r.y0 + NOTE_SIZE))
        xref = annot.xref
        if index is not None:
            self._move_in_stack(page, xref, index)
        return xref

    def _create_text(self, page, spec):
        doc = page.parent
        rect = fitz.Rect(spec["rect"])
        rot = page.rotation
        border = spec.get("width", 0) if spec["kind"] == "stamp" else 0
        stroke = tuple(spec.get("stroke") or (0, 0, 0))
        kw = {}
        if spec.get("fill"):
            kw["fill_color"] = spec["fill"]
        if border:
            kw["border_width"] = border
        pad = TEXT_PAD
        if spec["kind"] == "stamp":                       # centre vertically
            w, h = (rect.width, rect.height) if rot % 180 == 0 else (rect.height, rect.width)
            pad = max(0, (h - text_height(spec, w) + 2 * TEXT_PAD) / 2 + .15 * spec["size"])   # capitals sit high
        annot = page.add_freetext_annot(rect, _text_html(spec, pad), richtext=True, style=_text_css(spec),
                                        rotate=rot, opacity=spec.get("opacity", 1), **kw)
        if border:
            # PyMuPDF always draws the frame of rich text in black
            ap = int(doc.xref_get_key(annot.xref, "AP/N")[1].split()[0])
            rgb = "%g %g %g RG" % stroke
            doc.update_stream(ap, doc.xref_stream(ap).replace(b"0 0 0 RG", rgb.encode(), 1))
        # Standard keys, so that other applications see the real style too
        base = {"serif": "TiRo", "mono": "Cour"}.get(spec.get("font"), "Helv")
        doc.xref_set_key(annot.xref, "DA", fitz.get_pdf_str(
            "/%s %g Tf %g %g %g rg" % (base, spec.get("size", 12), *stroke)))
        doc.xref_set_key(annot.xref, "CL", "null")
        meta = {k: spec.get(k) for k in ("kind", "text", "font", "size", "bold", "align", "stroke", "fill", "width")}
        doc.xref_set_key(annot.xref, META_KEY, fitz.get_pdf_str(json.dumps(meta)))
        doc.xref_set_key(annot.xref, "Contents", fitz.get_pdf_str(spec.get("text", "")))
        doc.xref_set_key(annot.xref, "T", fitz.get_pdf_str(spec.get("author") or "MantıPDF"))
        return annot

    def fit_text(self, pno, spec):
        """Returns spec with its box grown so that all text is visible."""
        page = self._page(pno)
        out = copy.deepcopy(spec)
        r = fitz.Rect(spec["rect"]) * page.rotation_matrix
        r.normalize()
        need = text_height(spec, r.width) + 1
        if r.height < need:
            r.y1 = r.y0 + need
        r = r * page.derotation_matrix
        r.normalize()
        out["rect"] = list(r)
        return out

    def update(self, pno, xref, spec) -> int:
        """Replaces annotation ``xref`` by ``spec`` at the same stacking position."""
        page = self._page(pno)
        annot = self._find(page, xref)
        if annot is None:
            raise ValueError("Nesne bulunamadı.")
        if spec["kind"] == "other" or (spec.get("foreign") and spec.get("_moved_only")):
            # Keep the original appearance, only change the position
            annot.set_rect(fitz.Rect(spec["rect"]))
            return xref
        order = self._stack(page)
        index = order.index(xref) if xref in order else None
        new_xref = self.create(pno, spec)          # create first: a failure loses nothing
        page.delete_annot(self._find(page, xref))
        if index is not None:
            self._move_in_stack(page, new_xref, index)
        return new_xref

    def delete(self, pno, xref) -> bool:
        page = self._page(pno)
        annot = self._find(page, xref)
        if annot is None:
            return False
        page.delete_annot(annot)
        return True

    def restack(self, pno, xref, to_front):
        page = self._page(pno)
        self._move_in_stack(page, xref, len(self._stack(page)) if to_front else 0)

    def image(self, pno, xref, matrix):
        """(fitz.Pixmap with alpha) of a single annotation."""
        page = self._page(pno)          # must outlive the annotation object
        annot = self._find(page, xref)
        return annot.get_pixmap(matrix=matrix, alpha=True) if annot is not None else None

    def set_hidden(self, pno, xref, hidden):
        """Temporarily hides an annotation (used while it is being dragged)."""
        page = self._page(pno)          # must outlive the annotation object
        annot = self._find(page, xref)
        if annot is not None:
            flags = annot.flags
            annot.set_flags(flags | fitz.PDF_ANNOT_IS_HIDDEN if hidden else flags & ~fitz.PDF_ANNOT_IS_HIDDEN)

    # -------------------------------------------------------------- stacking
    @staticmethod
    def _stack(page):
        t, v = page.parent.xref_get_key(page.xref, "Annots")
        if t == "xref":
            v = page.parent.xref_object(int(v.split()[0]), compressed=True)
        return [int(x) for x in re.findall(r"(\d+)\s+0\s+R", v or "")]

    def _move_in_stack(self, page, xref, index):
        doc = page.parent
        order = self._stack(page)
        if xref not in order:
            return
        target = [x for x in order if x != xref]
        target.insert(index, xref)
        if target == order:
            return
        value = "[" + " ".join(f"{x} 0 R" for x in target) + "]"
        t, v = doc.xref_get_key(page.xref, "Annots")
        if t == "xref":
            doc.update_object(int(v.split()[0]), value)
        else:
            doc.xref_set_key(page.xref, "Annots", value)
