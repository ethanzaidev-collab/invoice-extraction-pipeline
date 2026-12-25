"""Reading amounts, quantities, rates and dates from printed text.

These parsers are strict on purpose. Text that could mean two things, or that breaks the
rules of its own number format (as a misread digit or separator often does), is not
guessed at: the result is ``None`` and a person looks at it.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

CURRENCY_SIGNS = {"S$": "SGD", "US$": "USD", "$": "USD", "£": "GBP", "€": "EUR"}
CURRENCY_CODES = ("USD", "GBP", "EUR", "SGD")
_MARKS = re.compile(r"US\$|S\$|\$|£|€|\b(?:USD|GBP|EUR|SGD)\b", re.IGNORECASE)
_MINUS = "-\u2212\u2013"

_MONTHS = {
    name: number
    for number, names in enumerate(
        (("january", "jan", "januar"), ("february", "feb", "februar"), ("march", "mar", "märz", "mär"), ("april", "apr"),
         ("may", "mai"), ("june", "jun", "juni"), ("july", "jul", "juli"), ("august", "aug"),
         ("september", "sep", "sept"), ("october", "oct", "oktober", "okt"), ("november", "nov"),
         ("december", "dec", "dezember", "dez")), 1)
    for name in names
}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _foreign_digits(text: str) -> bool:
    """Digits of other scripts look unlike the figures on these invoices, so they are not read as such."""
    return any(c.isdigit() and not c.isascii() for c in text)


def _number(body: str, thousands_ok: bool = True) -> Decimal | None:
    """Digits with separators, in English or continental style."""
    if _foreign_digits(body) or not re.fullmatch(r"\d[\d.,]*", body) or not body[-1].isdigit():
        return None
    dots, commas = body.count("."), body.count(",")
    if not dots and not commas:
        return Decimal(body)
    if dots and commas:
        point = "." if body.rfind(".") > body.rfind(",") else ","
        group = "," if point == "." else "."
        whole, _, rest = body.rpartition(point)
        if point in whole or len(rest) > 4:
            return None
    else:
        mark = "." if dots else ","
        tail = len(body) - body.rfind(mark) - 1
        if body.count(mark) == 1 and tail != 3:
            whole, rest, group = body[: body.find(mark)], body[-tail:], ""
        else:  # "1,250" or "1.250.000": groups of three, no decimals
            whole, rest, group = body, "", mark
    if group and group in whole:
        if not thousands_ok or not re.fullmatch(rf"[1-9]\d{{0,2}}(?:{re.escape(group)}\d{{3}})+", whole):
            return None
        whole = whole.replace(group, "")
    return Decimal(f"{whole}.{rest}" if rest else whole) if whole.isdigit() else None


def parse_money(text: str) -> Decimal | None:
    """``$1,234.50``, ``-SGD 12.00``, ``(£80.00)`` and ``1.234,50 €`` all work. Two decimals are required."""
    body = clean(text)
    negative = False
    if body.startswith("(") and body.endswith(")"):
        negative, body = True, body[1:-1].strip()
    body = _MARKS.sub(" ", body).strip()
    if body[:1] and body[0] in _MINUS:
        if negative:
            return None
        negative, body = True, body[1:].strip()
    if " " in body:
        return None
    value = _number(body)
    if value is None or value.as_tuple().exponent != -2:
        return None
    return -value if negative else value


def repair_money(text: str) -> Decimal | None:
    """An amount from a scan whose signs were misread while its digits look whole.

    ``S287.20`` for $287.20, ``SS86.37`` for S$86.37, ``$1.142,920.00`` for $1,142,920.00 and
    a minus read as a dot. This is a guess: the S could have been a 5. Whoever uses it must
    have a sum that proves it.
    """
    body = clean(text)
    minus = re.match(rf"[{_MINUS}·•] ?", body)
    body = body[minus.end() :] if minus else body
    body = re.sub(r"^(?:US\$|S\$|SS|S|\$|£|€) ?(?=\d)", "", body, flags=re.IGNORECASE)
    match = None if _foreign_digits(body) else re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+|\d+)[.,](\d{2})(?: ?€)?", body)
    if not match or (len(match[1]) > 1 and match[1][0] == "0"):
        return None
    value = Decimal(f"{re.sub(r'[.,]', '', match[1])}.{match[2]}")
    return -value if minus else value


def letter_for_sign(text: str) -> bool:
    """Whether an S stands where a currency sign or a 5 may have been printed."""
    return bool(re.match(rf"[{_MINUS}·•]? ?SS? ?\d", clean(text), re.IGNORECASE))


def parse_quantity(text: str) -> Decimal | None:
    body = clean(text)
    negative = body[:1] != "" and body[0] in _MINUS
    value = _number(body[1:].strip() if negative else body)
    return None if value is None else -value if negative else value


def parse_rate(text: str) -> Decimal | None:
    """A tax rate such as ``8.875%`` or ``19 %``. A lone separator is always the decimal point."""
    body = clean(text).strip("()@: ")
    match = None if _foreign_digits(body) else re.fullmatch(r"(\d{1,2})(?:[.,](\d{1,3}))?\s?%", body)
    return Decimal(f"{match[1]}.{match[2] or 0}") if match else None


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def parse_date(text: str, day_first: bool | None = None) -> tuple[date | None, bool]:
    """The date and whether it could be read two ways.

    ``04/11/2026`` is 4 November in London and 11 April in New York. ``day_first`` settles
    it when the country is known. Without it, such a date comes back as ambiguous.
    """
    body = clean(text).strip(",;. ")
    if _foreign_digits(body):
        return None, False
    label = re.match(r"([^\W\d]{3,})[.:]?(?=\d)", body)  # "Issued10 Oct 2026", a space lost in a scan
    if label and label[1].lower() not in _MONTHS:
        body = body[label.end() :]
    if match := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", body):
        return _make(int(match[1]), int(match[2]), int(match[3])), False
    if match := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})", body):
        return _make(int(match[3]), int(match[2]), int(match[1])), False
    if match := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})", body):
        first, second, year = int(match[1]), int(match[2]), int(match[3])
        if day_first is None:
            if first > 12 or second > 12 or first == second:
                return _make(year, *((second, first) if first > 12 else (first, second))), False
            return None, True
        return _make(year, *((second, first) if day_first else (first, second))), False
    if match := re.fullmatch(r"(\d{1,2})[. -]{0,2}([^\W\d]+)\.?[ -](\d{4}|\d{2})", body):
        month = _MONTHS.get(match[2].lower())
        return (_make(int(match[3]), month, int(match[1])) if month else None), False
    if match := re.fullmatch(r"([^\W\d]+)\.? (\d{1,2})(?:,? |[.,] ?)(\d{4})", body):  # "Aug 6.2026" is a comma read as a point
        month = _MONTHS.get(match[1].lower())
        return (_make(int(match[3]), month, int(match[2])) if month else None), False
    return None, False


def parse_currency(text: str) -> str | None:
    body = clean(text).upper()
    for code in CURRENCY_CODES:
        if re.search(rf"(?<![A-Z]){code}(?![A-Z])", body):
            return code
    for sign, code in CURRENCY_SIGNS.items():
        if sign in body:
            return code
    return None


def normal_account(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", clean(text).upper())


def account_checksum_ok(account: str) -> bool:
    """ISO 13616 check digits, for accounts written in IBAN form."""
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", account):
        return False
    return int("".join(str(int(c, 36)) for c in account[4:] + account[:4])) % 97 == 1


def normal_number(text: str) -> str:
    """An invoice number without the parts that vary between copies: spaces, punctuation, case, padding zeros."""
    groups = re.findall(r"[A-Z]+|\d+", clean(text).upper())
    return "-".join(g.lstrip("0") or "0" if g.isdigit() else g for g in groups)
