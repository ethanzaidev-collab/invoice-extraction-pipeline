"""From an untrusted file to upright page pictures and words with positions.

This module runs inside the worker process started by ``sandbox.py``, never in the web
server. It decides three things:

* whether a page's own text can be used, or the page has to be read from its picture;
* how to turn and straighten a scan before reading it;
* which text in the file is not visible on the page. Such text is reported and kept away
  from the extractor.
"""

from __future__ import annotations

import io
import itertools
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageOps
from rapidfuzz import fuzz

from invoicepipe import einvoice
from invoicepipe.words import Document, Ink, PageInfo, Word, layer_words_and_ink, number_lines

DPI = 170
MAX_PIXELS = 24_000_000
MAX_SIDE_POINTS = 4000
MOST_WORDS = 40_000  # twenty full pages of text have about 15,000
MOST_LETTERS = 300  # in one word: enough for a payment link
SMALLEST_READABLE = 3.2  # points, height of the character cell
PALEST = 2.0  # contrast of ink against what surrounds it, counted as WCAG does. On white that is a grey of #b7. Below it a reader overlooks the text
SHOWN = 70  # of 100: how much of a word the picture of the page has to show


class Unreadable(Exception):
    """The file cannot be processed. The message is shown to the user."""


@dataclass(frozen=True)
class Limits:
    max_pages: int = 20
    ocr_threads: int = 4


def sniff(data: bytes) -> str | None:
    """The file type from its first bytes. Names and declared types are not trusted."""
    if data[:1024].lstrip()[:5] == b"%PDF-":
        return "pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if einvoice.is_xml(data):
        return "xml"
    return None


@lru_cache(maxsize=1)
def _engine(threads: int):
    import logging

    from rapidocr import RapidOCR

    logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    engine = RapidOCR(params={"Global.log_level": "warning", "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                              "EngineConfig.onnxruntime.inter_op_num_threads": 1, "Rec.rec_batch_num": 12})
    engine(np.full((48, 160, 3), 255, np.uint8), use_det=False, use_cls=False, use_rec=True)  # loads the recogniser
    return engine


def recognise(crops: list[np.ndarray], threads: int) -> list[tuple[str, float]]:
    """Read many small pictures, each holding one line or word."""
    from rapidocr.ch_ppocr_rec.typings import TextRecInput

    if not crops:
        return []
    out = _engine(threads).text_rec(TextRecInput(img=crops))
    return list(zip(out.txts, map(float, out.scores), strict=True))


# Scans


def flatten(image: np.ndarray) -> np.ndarray:
    """Even out the paper of a scan: grain and shade become plain white, ink keeps its contrast.

    Without this, faint grain on an otherwise empty page can make the detection model report
    half the paper as text and find no line at all.
    """
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    rows, columns = grey.shape
    small = cv2.resize(grey, (48, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    paper = float(np.percentile(small, 90))
    if paper < 90:  # not dark ink on light paper: leave it alone
        return image
    small = np.where(small > 0.8 * paper, small, paper)  # coloured bars and pictures are not paper
    ground = cv2.resize(cv2.GaussianBlur(small, (0, 0), 3), (columns, rows), interpolation=cv2.INTER_CUBIC)
    level = grey.astype(np.float32) / np.maximum(ground, 1) * 255
    level = np.clip((level - 15) * 255 / (222 - 15), 0, 255).astype(np.uint8)
    return cv2.cvtColor(level, cv2.COLOR_GRAY2BGR)


def _quads(image: np.ndarray, threads: int) -> np.ndarray:
    found = _engine(threads)(image, use_det=True, use_cls=False, use_rec=False)
    return np.zeros((0, 4, 2)) if found is None or found.boxes is None else np.asarray(found.boxes, dtype=float)


def _crop(image: np.ndarray, quad: np.ndarray) -> np.ndarray:
    width = max(int(np.linalg.norm(quad[0] - quad[1])), 4)
    height = max(int(np.linalg.norm(quad[0] - quad[3])), 4)
    target = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32)
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(quad.astype(np.float32), target), (width, height), borderValue=(255, 255, 255))


def _score(image: np.ndarray, quads: np.ndarray, threads: int) -> float:
    """How well a sample of lines reads in this orientation."""
    wide = sorted(quads, key=lambda q: -np.linalg.norm(q[0] - q[1]))[:14]
    return sum(score * min(len(text), 20) for text, score in recognise([_crop(image, quad) for quad in wide], threads))


def upright(image: np.ndarray, threads: int) -> tuple[int, float]:
    """What has to be undone: the number of quarter turns, then a small tilt in degrees."""
    quads = _quads(image, threads)
    if len(quads) == 0:
        return 0, 0.0
    sides = [(np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[0] - q[3])) for q in quads]
    # RapidOCR orders corners by position, so a line that runs up the page is taller than wide.
    standing = sum(w for w, h in sides if h > 1.5 * w) + sum(h for w, h in sides if h > 1.5 * w)
    lying = sum(w for w, h in sides if w > 1.5 * h) + sum(h for w, h in sides if w > 1.5 * h)
    turns = (1, 3) if standing > lying else (0, 2)
    best, best_score, best_quads = 0, -1.0, quads
    for turn in turns:
        turned = np.ascontiguousarray(np.rot90(image, turn))
        found = quads if turn == 0 else _quads(turned, threads)
        score = _score(turned, found, threads)
        if score > best_score:
            best, best_score, best_quads = turn, score, found

    slopes = []
    for q in best_quads:
        width, height = np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[0] - q[3])
        if width > 6 * height:
            angle = np.degrees(np.arctan2(q[1][1] - q[0][1] + q[2][1] - q[3][1], q[1][0] - q[0][0] + q[2][0] - q[3][0]))
            slopes.append((angle, width))
    tilt = 0.0
    if slopes:
        slopes.sort()
        half, seen = sum(w for _, w in slopes) / 2, 0.0
        for angle, width in slopes:
            seen += width
            if seen >= half:
                tilt = float(angle)
                break
    return best, tilt if 0.12 <= abs(tilt) <= 15 else 0.0


def straighten(image: np.ndarray, turn: int, tilt: float) -> np.ndarray:
    image = np.ascontiguousarray(np.rot90(image, turn))
    if tilt:
        height, width = image.shape[:2]
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), tilt, 1.0)
        paper = [int(v) for v in np.percentile(image[::8, ::8].reshape(-1, 3), 75, axis=0)]  # fills the corners
        image = cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=paper)
    return image


def picture_words(image: np.ndarray, threads: int) -> list[Word]:
    """Read an upright page picture."""
    out = _engine(threads)(image, use_det=True, use_cls=False, use_rec=True, return_word_box=True)
    if out is None or not out.txts:
        return []
    height, width = image.shape[:2]
    words: list[Word] = []
    for text, quad, parts in zip(out.txts, out.boxes, out.word_results, strict=True):
        top, bottom = float(min(p[1] for p in quad)), float(max(p[1] for p in quad))
        left, right = float(min(p[0] for p in quad)), float(max(p[0] for p in quad))
        pieces = text.split()
        spans = _spans(pieces, parts, left, right, text)
        for piece, (a, b) in zip(pieces, spans, strict=True):
            for part, c, d in _unglue(piece, a, b):
                words.append(Word(0, 0, part, c / width, top / height, d / width, bottom / height, source="ocr"))
    return words


# Where the engine lost the space between a label and its value: "invoiceKC008208", "Subtotal:$12.00".
_GLUE = re.compile(r"(?<=[a-z.:)])(?=[A-Z]{1,4}[-/.]?\d)|(?<=[a-z:])(?=\d{4,})|(?<=[A-Za-z:)%])(?=-?(?:S\$|£|€)\d)|(?<=[A-RT-Za-z:)%])(?=-?\$\d)|(?<=[a-z]{3}:)(?=\S)|(?<=[A-Za-z]{3})(?=\d[\d,.]*[.,]\d\d$)")


def _unglue(piece: str, left: float, right: float) -> list[tuple[str, float, float]]:
    cuts = [0, *(m.start() for m in _GLUE.finditer(piece) if 0 < m.start() < len(piece)), len(piece)]
    unit = (right - left) / len(piece)
    return [(piece[a:b], left + a * unit, left + b * unit) for a, b in itertools.pairwise(cuts)]


def _spans(pieces: list[str], parts, left: float, right: float, text: str) -> list[tuple[float, float]]:
    """Left and right edge of each word, from the engine's word boxes when they fit the text."""
    boxes = [(p[0], min(c[0] for c in p[2]), max(c[0] for c in p[2])) for p in parts if p[0].strip()]
    spans: list[tuple[float, float]] = []
    index = 0
    for piece in pieces:
        start, joined = index, ""
        while index < len(boxes) and len(joined) < len(piece):
            joined += boxes[index][0].replace(" ", "")
            index += 1
        if joined != piece:
            break
        spans.append((boxes[start][1], boxes[index - 1][2]))
    if len(spans) == len(pieces):
        return spans
    # Fall back to sharing the line's width out by characters.
    unit = (right - left) / max(len(text), 1)
    spans, place = [], 0
    for piece in pieces:
        place = text.index(piece, place)
        spans.append((left + place * unit, left + (place + len(piece)) * unit))
        place += len(piece)
    return spans


def second_reading(image: np.ndarray, words: list[Word], threads: int) -> None:
    """Read every word that holds a digit again, larger, wider and with more contrast.

    Digits are where a misreading costs money, and the engine rarely makes the same slip on
    two different pictures of a word. Where the two readings differ the word is marked as
    doubtful. The one slip it does repeat is dropping one of several equal characters
    ("0003889" read as "003889"), so for those words the printed shapes are counted too.
    """
    height, width = image.shape[:2]
    checked: list[Word] = []
    crops: list[np.ndarray] = []
    for word in words:
        if not any(c.isdigit() for c in word.text):
            continue
        pad_x, pad_y = 0.35 * word.height * height, 0.12 * word.height * height
        x0, x1 = int(max(word.x0 * width - pad_x, 0)), int(min(word.x1 * width + pad_x, width))
        y0, y1 = int(max(word.y0 * height - pad_y, 0)), int(min(word.y1 * height + pad_y, height))
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        grey = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        grey = cv2.resize(grey, None, fx=2.3, fy=1.7, interpolation=cv2.INTER_CUBIC)
        grey = cv2.normalize(cv2.GaussianBlur(grey, (3, 3), 0), None, 0, 255, cv2.NORM_MINMAX)
        checked.append(word)
        crops.append(cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR))
    for word, (again, _) in zip(checked, recognise(crops, threads), strict=True):
        if _key(word.text) not in _key(again):
            word.doubt = again[:60] or "(nothing)"
        elif re.fullmatch(r"[A-Z0-9]*([A-Z0-9])\1[A-Z0-9]*", word.text):
            shapes = _count_shapes(image, word)
            if shapes > len(word.text):
                word.doubt = f"({shapes} characters printed, {len(word.text)} read)"


def _count_shapes(image: np.ndarray, word: Word) -> int:
    """How many separate characters are printed inside a word's box."""
    height, width = image.shape[:2]
    x0, x1 = int(max(word.x0 * width, 0)), int(min(word.x1 * width, width)) + 1
    y0, y1 = int(max(word.y0 * height, 0)), int(min(word.y1 * height, height)) + 1
    grey = cv2.resize(cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    _, ink = cv2.threshold(grey, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if (ink > 0).mean() > 0.5:  # light text on a dark bar
        ink = 255 - ink
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    tall = [s for s in stats[1:] if s[cv2.CC_STAT_HEIGHT] > 0.33 * grey.shape[0]]
    if not tall:
        return 0
    usual = float(np.median([s[cv2.CC_STAT_HEIGHT] for s in tall]))
    return sum(0.75 * usual < s[cv2.CC_STAT_HEIGHT] < 1.3 * usual for s in tall)


def _key(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


# PDF pages with a text layer


def _is_picture_page(page: pdfium.PdfPage) -> bool:
    """A page that is one big picture. A text layer on it is somebody else's OCR and is not used."""
    width, height = page.get_size()
    for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,), max_depth=3):
        left, bottom, right, top = obj.get_bounds()
        if (right - left) * (top - bottom) > 0.75 * width * height:
            return True
    return False


def split_hidden(words: list[Word], grey: np.ndarray, height_points: float) -> tuple[list[Word], list[tuple[Word, str]]]:
    """Separate words a person can see from words that are only in the file."""
    rows, columns = grey.shape
    seen: list[Word] = []
    hidden: list[tuple[Word, str]] = []
    for word in words:
        if word.x1 <= 0 or word.y1 <= 0 or word.x0 >= 1 or word.y0 >= 1:
            hidden.append((word, "outside the page"))
            continue
        if word.height * height_points < SMALLEST_READABLE:
            hidden.append((word, "too small to read"))
            continue
        x0, x1 = int(max(word.x0, 0) * columns), int(min(word.x1, 1) * columns) + 1
        y0, y1 = int(max(word.y0, 0) * rows), int(min(word.y1, 1) * rows) + 1
        patch = grey[y0:y1, x0:x1]
        if patch.size == 0 or int(patch.max()) - int(patch.min()) < 40:
            hidden.append((word, "same colour as the background"))
        else:
            seen.append(word)
    return seen, hidden


def _luminance(colour) -> float:
    part = np.asarray(colour, dtype=float) / 255
    part = np.where(part <= 0.03928, part / 12.92, ((part + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * part[0] + 0.7152 * part[1] + 0.0722 * part[2])


def _contrast(one, other) -> float:
    lighter, darker = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def split_pale(words: list[tuple[Word, Ink]], image: np.ndarray) -> tuple[list[Word], list[tuple[Word, str]]]:
    """Set aside words printed in nearly the colour of what is around them.

    The colour comes from the file and not from the picture, so white letters across a ruled line
    or on top of other text are found too, and thin grey print is not mistaken for pale print.
    Text that is not painted at all is left for the comparison with the picture: the text layer
    of a scanned page is of that kind, and it is honest when it says what the picture shows.
    """
    rows, columns = image.shape[:2]
    seen: list[Word] = []
    pale: list[tuple[Word, str]] = []
    for word, ink in words:
        if ink is not None and ink[3] > 0:
            tall = word.height * rows
            x0, x1 = int(max(word.x0 * columns - 0.4 * tall, 0)), int(min(word.x1 * columns + 0.4 * tall, columns)) + 1
            y0, y1 = int(max(word.y0 * rows - 0.15 * tall, 0)), int(min(word.y1 * rows + 0.15 * tall, rows)) + 1
            ground = np.median(image[y0:y1, x0:x1].reshape(-1, 3), axis=0)[::-1]  # most of a word's box is not ink
            printed = ink[3] / 255 * np.asarray(ink[:3], dtype=float) + (1 - ink[3] / 255) * ground
            if _contrast(printed, ground) < PALEST:
                pale.append((word, "almost the colour of the background"))
                continue
        seen.append(word)
    return seen, pale


def _beside(word: Word, seen: list[Word]) -> str:
    """What the reading of the whole page has at the place of a word."""
    middle = (word.y0 + word.y1) / 2
    near = [s for s in seen if abs((s.y0 + s.y1) / 2 - middle) < word.height * 0.7 and s.x1 > word.x0 - 0.01 and s.x0 < word.x1 + 0.01]
    return "".join(s.text for s in sorted(near, key=lambda s: s.x0))


def _closer_looks(words: list[Word], image: np.ndarray, threads: int) -> list[list[str]]:
    """Each word read again on its own, in three sizes."""
    height, width = image.shape[:2]
    crops = []
    for word in words:
        pad = word.height * 0.25
        y0, y1 = int(max(word.y0 - pad, 0) * height), int(min(word.y1 + pad, 1) * height)
        x0, x1 = int(max(word.x0 - pad, 0) * width), int(min(word.x1 + pad, 1) * width)
        crop = image[y0:max(y1, y0 + 2), x0:max(x1, x0 + 2)]
        crops += [cv2.resize(crop, None, fx=x, fy=y, interpolation=cv2.INTER_CUBIC) for x, y in ((1, 1), (2.2, 1.6), (2.4, 2.4))]
    texts = [text for text, _ in recognise(crops, threads)]
    return [texts[i:i + 3] for i in range(0, len(texts), 3)]


def compare_with_picture(words: list[Word], image: np.ndarray, threads: int, seen: list[Word] | None = None) -> list[tuple[Word, str]]:
    """Words with digits whose picture says something else than the text behind it.

    The page picture is read once. Where that reading does not contain the word's digits, the
    word is looked at again on its own before it is reported, so a slip of the OCR engine does
    not become an accusation.
    """
    seen = picture_words(image, threads) if seen is None else seen
    out: list[tuple[Word, str]] = []
    for word in words:
        digits = re.sub(r"\D", "", word.text)
        if len(digits) < 2:
            continue
        reading = _beside(word, seen)
        if digits in re.sub(r"\D", "", reading):
            continue
        readings = [reading, *_closer_looks([word], image, threads)[0]]
        if not any(digits in re.sub(r"\D", "", r) for r in readings):
            out.append((word, max(readings[1:], key=len).strip()[:60]))
    return out


_ALIKE = str.maketrans("01L582", "OIISBZ")  # shapes the engine takes for one another


def _letters(text: str) -> str:
    return _key(text).translate(_ALIKE)


def not_shown(words: list[Word], image: np.ndarray, threads: int, seen: list[Word]) -> list[tuple[Word, str]]:
    """Words without a number in them that the picture of the page does not show.

    This is what finds text under a picture, text cut away, text that is not painted but sits on
    a ruled line, and a name in the text layer that differs from the printed one. A word counts as
    shown when the reading of the page has it at its place, or most of it: the engine may get a
    letter wrong. Words of one or two letters are not judged.
    """
    doubtful: list[tuple[Word, str]] = []
    for word in words:
        wanted = _letters(word.text)
        if len(wanted) < 3 or len(re.sub(r"\D", "", word.text)) >= 2:
            continue
        reading = _letters(_beside(word, seen))
        if wanted not in reading and fuzz.partial_ratio(wanted, reading) < SHOWN:
            doubtful.append((word, wanted))
    out: list[tuple[Word, str]] = []
    for (word, wanted), looks in zip(doubtful, _closer_looks([w for w, _ in doubtful], image, threads), strict=True):
        if not any(wanted in _letters(look) or fuzz.ratio(wanted, _letters(look)) >= SHOWN for look in looks):
            out.append((word, "covered or never painted"))
    return out


def _phrases(hidden: list[tuple[Word, str]]) -> list[dict]:
    """Hidden words joined into runs, so a reviewer reads a sentence and not forty words."""
    out: list[dict] = []
    for word, reason in sorted(hidden, key=lambda h: (h[0].page, h[0].y0, h[0].x0)):
        last = out[-1] if out else None
        if last and last["reason"] == reason and last["page"] == word.page and abs(last["y0"] - word.y0) < 0.03:
            last["text"] = (last["text"] + " " + word.text)[:600]
            last["x0"], last["x1"] = min(last["x0"], word.x0), max(last["x1"], word.x1)
            last["y0"], last["y1"] = min(last["y0"], word.y0), max(last["y1"], word.y1)
        else:
            out.append({"kind": "hidden", "text": word.text, "reason": reason, "page": word.page,
                        "x0": word.x0, "y0": word.y0, "x1": word.x1, "y1": word.y1})
    return [{k: round(v, 5) if isinstance(v, float) else v for k, v in item.items()} for item in out]


# Files


def _open_picture(data: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data)) as picture:
            if picture.width * picture.height > MAX_PIXELS * 2:
                raise Unreadable("The picture is too large.")
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            side = max(picture.size)
            if side > 3400:
                picture.thumbnail((3400, 3400))
            elif side < 1300:
                picture = picture.resize((picture.width * 1500 // side, picture.height * 1500 // side), Image.Resampling.BICUBIC)
            return cv2.cvtColor(np.asarray(picture), cv2.COLOR_RGB2BGR)
    except Unreadable:
        raise
    except Exception as error:
        raise Unreadable("The picture is damaged and cannot be opened.") from error


def _attached(pdf: pdfium.PdfDocument) -> dict | None:
    """The e-invoice data that a ZUGFeRD or Factur-X file carries. Other attachments are not opened."""
    for index in range(min(pdf.count_attachments(), 50)):
        attachment = pdf.get_attachment(index)
        if attachment.get_name().strip().lower() not in einvoice.ATTACHMENTS:
            continue
        try:
            return einvoice.parse(bytes(attachment.get_data()))
        except einvoice.NotAnEInvoice as error:
            return {"error": str(error)}
        except pdfium.PdfiumError:
            return {"error": "The attachment is damaged."}
    return None


def _read_xml(data: bytes, pages_dir: Path | None) -> Document:
    try:
        found = einvoice.parse(data)
    except einvoice.NotAnEInvoice as error:
        raise Unreadable(str(error)) from error
    pictures, words, places = einvoice.draw(found)
    if pages_dir is not None:
        for index, picture in enumerate(pictures, 1):
            picture.save(pages_dir / f"page-{index}.jpg", quality=90)
    doc = Document([PageInfo(i, einvoice.WIDTH, einvoice.HEIGHT, "data") for i in range(len(pictures))], number_lines(words))
    doc.einvoice = {**found, "places": {path: [w.id for w in part] for path, part in places.items()}}
    return doc


def split(data: bytes, ranges: list[tuple[int, int]]) -> list[bytes]:
    """The pages of a PDF as separate files. Ranges count from 1 and include their last page."""
    out = []
    with pdfium.PdfDocument(data) as pdf:
        for first, last in ranges:
            with pdfium.PdfDocument.new() as part:
                part.import_pages(pdf, list(range(first - 1, last)))
                target = io.BytesIO()
                part.save(target)
                out.append(target.getvalue())
    return out


def read(data: bytes, limits: Limits, pages_dir: Path | None = None) -> Document:
    """Read a file. Page pictures are written to ``pages_dir`` as page-1.jpg, page-2.jpg, ..."""
    kind = sniff(data)
    if kind is None:
        raise Unreadable("Only PDF, JPG, PNG and e-invoice XML files can be read.")
    if kind == "xml":
        return _read_xml(data, pages_dir)
    doc = Document()
    words: list[Word] = []
    hidden: list[tuple[Word, str]] = []
    mismatches: list[tuple[Word, str]] = []

    def finish_page(index: int, image: np.ndarray, page_words: list[Word], info: PageInfo) -> None:
        for word in page_words:
            word.page, word.text = index, word.text[:MOST_LETTERS]
        words.extend(page_words)
        if len(words) + len(hidden) > MOST_WORDS:
            raise Unreadable("The file holds far more text than an invoice.")
        doc.pages.append(info)
        if pages_dir is not None:
            cv2.imwrite(str(pages_dir / f"page-{index + 1}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 82])

    def read_picture(index: int, image: np.ndarray, size: tuple[float, float]) -> None:
        turn, tilt = upright(flatten(image), limits.ocr_threads)
        image = straighten(image, turn, tilt)
        level = flatten(image)
        found = picture_words(level, limits.ocr_threads)
        second_reading(image, found, limits.ocr_threads)
        rotation, skew = (turn * 90) % 360, round(tilt, 2)
        if rotation in (90, 270):
            size = size[::-1]
        finish_page(index, image, found, PageInfo(index, *size, "ocr", rotation, skew))

    if kind != "pdf":
        image = _open_picture(data)
        read_picture(0, image, (image.shape[1] * 72 / DPI, image.shape[0] * 72 / DPI))
    else:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            reason = "The PDF is protected by a password." if "assword" in str(error) else "The PDF is damaged and cannot be opened."
            raise Unreadable(reason) from error
        with pdf:
            if len(pdf) == 0:
                raise Unreadable("The PDF has no pages.")
            if len(pdf) > limits.max_pages:
                raise Unreadable(f"The PDF has {len(pdf)} pages. The limit is {limits.max_pages}.")
            doc.einvoice = _attached(pdf)
            for index in range(len(pdf)):
                page = pdf[index]
                width, height = page.get_size()
                if not (20 < width < MAX_SIDE_POINTS and 20 < height < MAX_SIDE_POINTS):
                    raise Unreadable(f"Page {index + 1} has an unusual size and was not opened.")
                scale = min(DPI / 72, (MAX_PIXELS / (width * height)) ** 0.5)
                image = page.render(scale=scale, rev_byteorder=False, prefer_bgrx=False).to_numpy()
                image = np.ascontiguousarray(image[:, :, :3] if image.ndim == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR))
                layer = [] if _is_picture_page(page) else layer_words_and_ink(page)
                inks = {id(word): ink for word, ink in layer}
                seen, unseen = split_hidden([word for word, _ in layer], cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), height) if layer else ([], [])
                seen, pale = split_pale([(word, inks[id(word)]) for word in seen], image)
                unseen += pale
                differing: list[tuple[Word, str]] = []
                if sum(len(w.text) for w in seen) >= 25:
                    read_again = picture_words(image, limits.ocr_threads)
                    for word, reading in compare_with_picture(seen, image, limits.ocr_threads, read_again):
                        # Another number at that place is a text layer that lies. No number there is text nobody can see.
                        if len(re.sub(r"\D", "", reading)) >= 2:
                            differing.append((word, reading))
                        else:
                            unseen.append((word, "covered or never painted"))
                    unseen += not_shown(seen, image, limits.ocr_threads, read_again)
                    gone = {id(word) for word, _ in unseen}
                    seen = [word for word in seen if id(word) not in gone]
                for word, _ in unseen:
                    word.page, word.text = index, word.text[:MOST_LETTERS]
                hidden += unseen
                if sum(len(w.text) for w in seen) < 25:
                    read_picture(index, image, (width, height))
                    continue
                finish_page(index, image, seen, PageInfo(index, width, height, "text"))
                mismatches += differing

    doc.words = number_lines(words)
    doc.hidden = _phrases(hidden)
    for word, reading in mismatches:
        doc.hidden.append({"kind": "mismatch", "text": word.text, "reason": f"the page shows {reading or 'something else'}", "word": word.id,
                           "page": word.page, "x0": round(word.x0, 5), "y0": round(word.y0, 5), "x1": round(word.x1, 5), "y1": round(word.y1, 5)})
    return doc
