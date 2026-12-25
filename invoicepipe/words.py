"""Words with positions: the one form in which the rest of the pipeline sees a document.

A word has a number. The extractor answers with word numbers, and code reads the values
from the words, so every figure in the system can be traced to a place on a page.

Positions are fractions of the page (origin top left).
"""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, field
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c


@dataclass
class Word:
    id: int
    page: int
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    line: int = 0
    source: str = "text"  # "text" from the file's text layer, "ocr" read from the picture
    doubt: str | None = None  # a second reading of the picture that did not agree

    @property
    def box(self) -> tuple[float, float, float, float]:
        return self.x0, self.y0, self.x1, self.y1

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass
class PageInfo:
    number: int
    width: float  # in points
    height: float
    source: str  # "text", "ocr" or "data" for a page drawn from an e-invoice
    rotation: int = 0  # quarter turns undone, in degrees
    skew: float = 0.0  # small tilt undone, in degrees


@dataclass
class Document:
    pages: list[PageInfo] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    # Words of the text layer that are not visible on the page. They are never shown to the
    # extractor. Each has the reason it was set aside.
    hidden: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # The data of an electronic invoice, when the file is one or carries one. See einvoice.py.
    einvoice: dict[str, Any] | None = None

    def by_id(self) -> dict[int, Word]:
        return {w.id: w for w in self.words}

    def to_json(self) -> dict[str, Any]:
        return {"pages": [asdict(p) for p in self.pages], "words": [_round(asdict(w)) for w in self.words],
                "hidden": self.hidden, "warnings": self.warnings, **({"einvoice": self.einvoice} if self.einvoice else {})}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Document:
        return cls([PageInfo(**p) for p in data["pages"]], [Word(**w) for w in data["words"]],
                   list(data["hidden"]), list(data["warnings"]), data.get("einvoice"))


def _round(word: dict[str, Any]) -> dict[str, Any]:
    return {k: round(v, 5) if isinstance(v, float) else v for k, v in word.items()}


# The colour a word is printed in: red, green, blue and opacity, each 0 to 255. Opacity 0 is text that is
# not painted at all. None where the file does not say.
Ink = tuple[int, int, int, int] | None


def _ink(text_page: pdfium.PdfTextPage, index: int, slots: tuple) -> Ink:
    thing = pdfium_c.FPDFText_GetTextObject(text_page, index)
    mode = pdfium_c.FPDFTextObj_GetTextRenderMode(thing) if thing else 0
    if mode in (3, 7):  # neither filled nor outlined
        return 0, 0, 0, 0
    ask = pdfium_c.FPDFText_GetStrokeColor if mode in (1, 5) else pdfium_c.FPDFText_GetFillColor
    if not ask(text_page, index, *slots):
        return None
    red, green, blue, opacity = (int(s.value) for s in slots)
    return red, green, blue, opacity


def layer_words(page: pdfium.PdfPage) -> list[Word]:
    """Words of a page's text layer, split at spaces and at gaps, in reading order."""
    return [word for word, _ in layer_words_and_ink(page)]


def layer_words_and_ink(page: pdfium.PdfPage) -> list[tuple[Word, Ink]]:
    """The words of the text layer, each with the colour it is printed in. A change of colour ends a word."""
    width, height = page.get_size()
    text_page = page.get_textpage()
    count = text_page.count_chars()
    words: list[tuple[Word, Ink]] = []
    current: list[tuple[str, float, float, float, float, Ink]] = []
    slots = tuple(ctypes.c_uint() for _ in range(4))

    def flush() -> None:
        if current:
            text = "".join(c[0] for c in current)
            words.append((Word(0, 0, text, min(c[1] for c in current) / width, 1 - max(c[4] for c in current) / height,
                               max(c[3] for c in current) / width, 1 - min(c[2] for c in current) / height), current[0][5]))
            current.clear()

    for index in range(count):
        code = pdfium_c.FPDFText_GetUnicode(text_page, index)
        if code in (10, 13) and pdfium_c.FPDFText_IsGenerated(text_page, index) == 1:
            # PDFium guesses at line ends, sometimes in the middle of a word. The gaps below decide instead.
            continue
        char = chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else ""
        if not char or char.isspace() or code < 32 or char == "\u00a0":
            flush()
            continue
        # The loose box spans the font's full height, so words of one line share a band.
        left, bottom, right, top = text_page.get_charbox(index, loose=True)
        ink = _ink(text_page, index, slots)
        if current:
            last = current[-1]
            size = max(top - bottom, 1.0)
            if abs(bottom - last[2]) > size * 0.5 or left - last[3] > size * 0.17 or last[1] - left > size * 0.5:
                flush()
            elif ink != last[5] and ink is not None and last[5] is not None:
                flush()  # otherwise one visible letter would vouch for a word of invisible ones
        current.append((char, left, bottom, right, top, ink))
    flush()
    text_page.close()
    return words


def number_lines(words: list[Word]) -> list[Word]:
    """Sort into reading order, give each printed line a number and each word its id.

    Two words share a line when their middles are closer than half a word height.
    """
    ordered: list[Word] = []
    line_no = 0
    for page in sorted({w.page for w in words}):
        rows: list[list[Word]] = []
        for word in sorted((w for w in words if w.page == page), key=lambda w: (w.y0 + w.y1) / 2):
            middle = (word.y0 + word.y1) / 2
            for row in reversed(rows[-6:]):
                anchor = row[0]
                if abs(middle - (anchor.y0 + anchor.y1) / 2) < min(word.height, anchor.height) * 0.5:
                    row.append(word)
                    break
            else:
                rows.append([word])
        for row in rows:
            line_no += 1
            for word in sorted(row, key=lambda w: w.x0):
                word.line = line_no
                ordered.append(word)
    for index, word in enumerate(ordered, 1):
        word.id = index
    return ordered
