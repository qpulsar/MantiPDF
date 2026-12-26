"""Text search that understands Turkish letters.

MuPDF's own search only ignores case for ASCII ("şeker" does not find
"ŞEKER", "ığdır" does not find "Iğdır"), so matching is done here.
"""
import fitz

_FLAGS = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_MEDIABOX_CLIP


def _fold_char(c):
    return "i" if c in "İIıi" else c.lower()


def fold(text: str) -> str:
    """Lower case, dotted/dotless i treated alike, white space collapsed."""
    return " ".join("".join(_fold_char(c) for c in text).split())


def page_text(page) -> str:
    return fold(page.get_text("text", flags=_FLAGS))


def find_on_page(page, needle: str) -> list[list[fitz.Rect]]:
    """All matches in reading order; each match has one rectangle per line."""
    needle = fold(needle)
    if not needle:
        return []
    chars, boxes = [], []                 # folded characters and (line, bbox)
    line_no = 0
    for block in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
        for line in block.get("lines", ()):
            line_no += 1
            for span in line["spans"]:
                for ch in span["chars"]:
                    folded = _fold_char(ch["c"])
                    if folded.isspace() or not folded:
                        folded = " "
                    for f in folded:
                        if f == " " and (not chars or chars[-1] == " "):
                            continue
                        chars.append(f)
                        boxes.append((line_no, ch["bbox"]))
            if chars and chars[-1] != " ":
                chars.append(" ")         # a match may continue on the next line
                boxes.append(None)
    text = "".join(chars)
    hits, start = [], text.find(needle)
    while start >= 0:
        end = start + len(needle)
        lines = {}
        for box in boxes[start:end]:
            if box:
                r = fitz.Rect(box[1])
                lines[box[0]] = lines[box[0]] | r if box[0] in lines else r
        hits.append(list(lines.values()))
        start = text.find(needle, end)
    return hits
