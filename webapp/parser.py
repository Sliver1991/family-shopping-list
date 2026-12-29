"""Bulk item text parser supporting comma/newline and inline quantity rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

_SPLIT_RE = re.compile(r"[\r\n,]+")

# Matches suffix quantities like: "milk x2", "milk x 2", "milk 2x", "milk *3", "חלב x2", "хлеб х3", "milk ×2"
_SUFFIX_QTY_RE = re.compile(
    r"^(?P<name>.+?)\s+(?:[xX×*\u0445\u0425]\s*(?P<qty>[1-9]\d*)|(?P<qty2>[1-9]\d*)\s*[xX×\u0445\u0425])$"
)

# Matches prefix quantities like: "2x milk", "2 x milk", "x3 apples", "2* milk", "2х пастрома", "2× milk"
_PREFIX_QTY_RE = re.compile(
    r"^(?:(?P<qty>[1-9]\d*)\s*[xX×*\u0445\u0425]|[xX×\u0445\u0425]\s*(?P<qty2>[1-9]\d*))\s+(?P<name>.+)$"
)


@dataclass(frozen=True)
class ParsedWebItem:
    """Single item parsed from bulk input text.

    ``explicit_qty`` is ``None`` when no inline multiplier (e.g. ``x2``) was provided,
    allowing the shopping list quantity field to stay blank by default.
    """

    name: str
    explicit_qty: int | None = None


def parse_web_item_token(token: str) -> ParsedWebItem | None:
    """Parse a single trimmed item token with an optional inline quantity multiplier."""
    cleaned = token.strip()
    if not cleaned:
        return None

    match = _SUFFIX_QTY_RE.match(cleaned) or _PREFIX_QTY_RE.match(cleaned)
    if match:
        name = match.group("name").strip()
        qty_raw = match.group("qty") or match.group("qty2")
        if name and qty_raw:
            return ParsedWebItem(name=name, explicit_qty=int(qty_raw))

    return ParsedWebItem(name=cleaned, explicit_qty=None)


def parse_web_items_text(raw_text: str) -> list[ParsedWebItem]:
    """Split comma- and/or newline-separated text into ``ParsedWebItem`` entries."""
    items: list[ParsedWebItem] = []
    for token in _SPLIT_RE.split(raw_text or ""):
        parsed = parse_web_item_token(token)
        if parsed is not None:
            items.append(parsed)
    return items


def collapse_parsed_items(items: Sequence[ParsedWebItem]) -> list[ParsedWebItem]:
    """Collapse duplicate item names within one paste batch (case-insensitive).

    If an item appears only once with ``explicit_qty=None``, it remains ``None`` so
    the active shopping list quantity stays blank. If repeated in the same batch,
    unspecified occurrences count as 1 and are summed.
    """
    collapsed: dict[str, tuple[ParsedWebItem, int]] = {}
    for item in items:
        key = item.name.casefold()
        if key not in collapsed:
            collapsed[key] = (item, 1)
        else:
            prev, count = collapsed[key]
            prev_qty = prev.explicit_qty if prev.explicit_qty is not None else 1
            add_qty = item.explicit_qty if item.explicit_qty is not None else 1
            collapsed[key] = (
                ParsedWebItem(name=prev.name, explicit_qty=prev_qty + add_qty),
                count + 1,
            )
    return [entry[0] for entry in collapsed.values()]
