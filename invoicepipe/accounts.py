"""Finding bank account numbers on a page, wherever they stand and whatever anybody says about them."""

from __future__ import annotations

import re

from invoicepipe.values import normal_account
from invoicepipe.words import Document, Word

SHORTEST, LONGEST = 14, 34
_SPLIT = re.compile(r"(?:^|[a-z.:)])([A-Z]{2})$")  # OCR sometimes puts a gap between the country and the check digits
_START = re.compile(r"(?:^|[a-z.:)])([A-Z]{2}\d{2}(?:[A-Z0-9]{0,30}))[.,;]?$")


def _lines(doc: Document) -> list[list[Word]]:
    rows: dict[int, list[Word]] = {}
    for word in doc.words:
        rows.setdefault(word.line, []).append(word)
    return list(rows.values())


def _near(left: Word, right: Word) -> bool:
    return right.x0 - left.x1 <= 2 * left.height


def find_accounts(doc: Document) -> list[tuple[list[Word], str]]:
    """Every number in IBAN form: its words and the number itself. Handles numbers printed in groups and wrapped in a narrow column."""
    lines = _lines(doc)
    out: list[tuple[list[Word], str]] = []
    for index, line in enumerate(lines):
        for start, word in enumerate(line):
            following = line[start + 1] if start + 1 < len(line) else None
            if head := _START.search(word.text):
                part, number = [word], head[1]
            elif following and (head := _SPLIT.search(word.text)) and re.match(r"\d{2}[A-Z0-9]*[.,;]?$", following.text) and _near(word, following):
                part, number = [word, following], head[1] + normal_account(following.text)
            else:
                continue
            closed = part[-1].text[-1] in ".,;"
            for later in line[start + len(part) :]:
                if closed or not re.fullmatch(r"[A-Z0-9]{1,4}[.,;]?", later.text) or not _near(part[-1], later):
                    break
                part.append(later)
                number += normal_account(later.text)
                closed = later.text[-1] in ".,;"
            for below in lines[index + 1 : index + 5]:
                if closed or len(number) >= 22 or below[0].page != word.page or below[0].y0 - part[-1].y0 > 2.4 * word.height:
                    break
                rest = [w for w in below if abs(w.x0 - word.x0) < 0.12 and re.fullmatch(r"[A-Z0-9]{2,4}", w.text)]
                if rest and abs(rest[0].x0 - word.x0) < 0.01:
                    part += rest
                    number += "".join(w.text for w in rest)
            if SHORTEST <= len(number) <= LONGEST and sum(c.isdigit() for c in number) >= 8:
                out.append((part, number))
    return out


_PIECE = re.compile(r"(?=[^\d]*\d)[A-Za-z0-9]{1,4}|[A-Z]{2,4}|(?=(?:[^\d]*\d){8})[A-Za-z0-9]{12,34}")


def account_like(doc: Document) -> list[tuple[list[Word], str]]:
    """Everything that might be an account number, also when a character was misread.

    Looser than find_accounts on purpose, for the two places where missing one costs more than
    taking something else for one: masking, and asking a person.
    """
    lines = _lines(doc)
    pieces = [[w for w in line if _PIECE.fullmatch(w.text.strip(".,;:|"))] for line in lines]
    runs: list[list[Word]] = []
    for line, found in zip(lines, pieces, strict=True):
        place = {w.id: i for i, w in enumerate(line)}
        for word in found:
            last = runs[-1][-1] if runs else None
            if last and last.line == word.line and place[word.id] == place[last.id] + 1 and _near(last, word):
                runs[-1].append(word)
            else:
                runs.append([word])
    # In a narrow column the groups stand below each other. Only groups of four are followed downwards: a column of quantities looks much the same otherwise.
    joined: list[tuple[list[Word], bool]] = []
    for run in runs:
        above = next((
            entry for entry in reversed(joined)
            if entry[0][-1].page == run[0].page and entry[0][-1].line < run[0].line <= entry[0][-1].line + 4 and abs(entry[0][0].x0 - run[0].x0) < 0.01
            and run[0].y0 - entry[0][-1].y0 <= 2.4 * run[0].height and len(entry[0][-1].text) == 4
        ), None)  # fmt: skip
        if above:
            above[0].extend(run)
            joined[joined.index(above)] = (above[0], True)
        else:
            joined.append((run, False))
    out = []
    for run, stacked in joined:
        while len(run) > 1 and run[0].text.isalpha() and re.match(r"[A-Z]{2}(\d{2}|$)", run[1].text):
            run = run[1:]  # the word IBAN in front
        number = "".join(normal_account(w.text) for w in run)
        digits = sum(c.isdigit() for c in number)
        # Accounts are printed in groups of four or in one piece. A date next to an order number is neither.
        sizes = [len(normal_account(w.text)) for w in run]
        if (sizes.count(4) >= 3 or max(sizes) >= 12) and digits >= 10 and (not stacked or digits < len(number)):
            out.append((run, number))
    return out
