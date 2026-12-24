"""What the models and the embedder read about a product, and the fixed part of the instructions."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Mapping, Sequence

from connector_kit.core import FieldRequest, ValueList

CATEGORY = "category"
TYPE = "type"
TAGS = "tags"

COLUMNS: Mapping[str, str] = {CATEGORY: "Product category", TYPE: "Type", TAGS: "Tags"}
"""Field asked of a model -> the Shopify column it fills."""

BODY = "Description"
"""The long text column: HTML is stripped and it is cut to `body_max_words`."""

TYPE_MAX_WORDS = 4
TAG_MAX_CHARS = 255
"""Shopify's limit for one product tag."""

_TAG = re.compile(r"<[^>]*>")
_BLOCK = re.compile(r"<\s*(br|/p|/div|/li|/h[1-6])\b[^>]*>", re.IGNORECASE)
_SPACE = re.compile(r"\s+")
_BROKEN_NUMBER = re.compile(r"\d\s*[.,/]\s*\d")
_TAG_JOINERS = re.compile(r"[,;/&|_]")
_APOSTROPHES = re.compile(r"['\u2019]")

BASE_INSTRUCTIONS = """\
Each unit is one product from an online store's product list: its title and, when present, the vendor and the start
of the description. Fill three fields.

category: the product's category from the Shopify product taxonomy, a full path written exactly as in the list of
allowed values. Choose the most specific category that is certainly right; if the text does not tell the subtype,
answer the parent category, never a guessed leaf. Answer Other when nothing in the list fits this product.

type: the product type a shopper would search for, one to four words, singular, in the language of the title
(for example "Refrigerator", "Running Shoe").

tags: a few short tags for search and collections: material, use, audience, style. Letters, digits, spaces and
hyphens only, no commas. Leave out a tag that needs a decimal point or another symbol (such as 3.5 GHz); never drop or
replace the symbol to make it fit. Do not repeat the vendor or the type as a tag."""


def clean(text: str, max_words: int | None = None) -> str:
    """Plain text from a cell that may hold HTML: tags removed, entities decoded, spaces collapsed, cut by words."""
    text = _BLOCK.sub(" ", text)
    text = html.unescape(_TAG.sub("", text))
    words = _SPACE.sub(" ", text).strip().split(" ")
    if max_words is not None and len(words) > max_words:
        words = words[:max_words]
    return " ".join(w for w in words if w)


def query_text(texts: Mapping[str, str]) -> str:
    """The text the embedder reads for a product: its text columns, non-empty ones, in order."""
    return ". ".join(v for v in texts.values() if v)


def instructions(labeling_rules: str | None) -> str:
    if not labeling_rules or not labeling_rules.strip():
        return BASE_INSTRUCTIONS
    rules = labeling_rules.strip()
    return f"{BASE_INSTRUCTIONS}\n\nLabeling rules of this store (they win over the rules above):\n{rules}"


def requests(values: ValueList, max_tags: int) -> Sequence[FieldRequest]:
    return (
        FieldRequest(
            CATEGORY,
            "enum",
            values=values,
            escape="Other",
            required=True,
            description="Full category path exactly as in the list. Other if nothing in the list fits this product.",
        ),
        FieldRequest(
            TYPE,
            "string",
            max_words=TYPE_MAX_WORDS,
            description="Product type, one to four words.",
        ),
        FieldRequest(
            TAGS,
            "list",
            max_items=max_tags,
            description=f"Up to {max_tags} short tags: letters, digits, spaces and hyphens.",
        ),
    )


def clean_tag(text: str) -> str:
    """One tag by Shopify's rule (letters, digits, hyphens; spaces between words), or "" when it cannot be one.

    Accents on Latin letters are removed, joining symbols become spaces, apostrophes go. A tag whose meaning would
    change without its symbol (3.5 GHz, C++, 50%) is refused, not altered.
    """
    if _BROKEN_NUMBER.search(text):
        return ""
    text = _APOSTROPHES.sub("", _TAG_JOINERS.sub(" ", text))
    text = _SPACE.sub(" ", "".join(_plain_letter(c) for c in unicodedata.normalize("NFC", text))).strip(" -")
    if len(text) > TAG_MAX_CHARS or not all(c.isalnum() or c in " -" or unicodedata.combining(c) for c in text):
        return ""
    return text


def _plain_letter(char: str) -> str:
    """A Latin letter without its accent; any other character as it is (other alphabets keep their letters)."""
    base = unicodedata.normalize("NFD", char)[0]
    return base if base.isascii() and base.isalpha() else char


def tags_cell(items: Sequence[str], max_items: int) -> str:
    """Tags as one Shopify cell: `a, b, c`; unusable tags and duplicates (case ignored) dropped, at most `max_items`."""
    seen: dict[str, str] = {}
    for item in items:
        tag = clean_tag(item)
        if tag and tag.casefold() not in seen:
            seen[tag.casefold()] = tag
    return ", ".join(list(seen.values())[:max_items])
