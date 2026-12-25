"""Which ledger account a line belongs to, learned from how lines were booked before.

No model takes part. A suggestion is a count: this item went to this account seven times out
of seven. It is *sure* only when people booked it the same way more than once. Anything less is shown
as a guess and waits for a person. Lines that passed without a person are never counted as
evidence, or the system would come to believe itself.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

from rapidfuzz import fuzz

from invoicepipe.orders import key

AGREE = 0.8  # share of earlier lines that must have gone to the same account
ALIKE = 82
MISREAD = 90  # how alike two descriptions with the same digits are when a scan got a letter wrong
WHOLE_VENDOR = 10  # lines a vendor needs, all in one account, before a new item simply follows them


@dataclass(frozen=True)
class Use:
    """How often people booked an item of a vendor to an account."""

    vendor_id: str
    description: str
    account: str
    uses: int


@dataclass
class Suggestion:
    account: str | None = None
    sure: bool = False
    why: str = ""
    by: str | None = None  # the person who chose it, once somebody did

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def suggest(description: str | None, history: Iterable[Use]) -> Suggestion:
    """The account for one line, from the earlier lines of the same vendor."""
    history = list(history)
    wanted = key(description)
    if not wanted:
        return Suggestion(why="The line has no description.")
    digits = [c for c in wanted if c.isdigit()]
    same = _count(u for u in history if key(u.description) == wanted) or _count(
        u for u in history if fuzz.ratio(key(u.description), wanted) >= MISREAD and [c for c in key(u.description) if c.isdigit()] == digits)
    if same:
        (account, uses), total = same.most_common(1)[0], same.total()
        if total == 1:
            return Suggestion(account, False, "Booked there once before.")
        if uses / total >= AGREE:
            return Suggestion(account, True, f"Booked there on {uses} of {total} earlier lines of this item.")
        return Suggestion(account, False, f"Earlier lines of this item disagree: {uses} of {total} went there.")
    whole = _count(history)
    if len(whole) == 1 and whole.total() >= WHOLE_VENDOR:
        return Suggestion(next(iter(whole)), True, f"New item. All {whole.total()} earlier lines of this vendor went there.")
    words = lambda text: re.sub(r"[\W_]+", " ", text or "").casefold().strip()
    near = [u for u in history if fuzz.token_set_ratio(words(description), words(u.description)) >= ALIKE]
    alike = _count(near)
    if alike:
        (account, uses), total = alike.most_common(1)[0], alike.total()
        if uses / total >= AGREE:
            return Suggestion(account, False, f"New item. Similar to {near[0].description}, which went there.")
    return Suggestion(why="Nothing like this was booked for this vendor before.")


def _count(uses: Iterable[Use]) -> Counter[str]:
    out: Counter[str] = Counter()
    for use in uses:
        out[use.account] += use.uses
    return out
