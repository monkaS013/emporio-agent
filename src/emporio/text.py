"""Small text helpers shared by the data layer."""

from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    """Lowercase and strip accents, so 'Violão' and 'violao' compare equal."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.lower().strip()


def compact(text: str) -> str:
    """Normalized text with everything that is not a letter or digit removed.

    Lets 'GD-20', 'gd 20' and 'GD20' match each other.
    """
    return re.sub(r"[^a-z0-9]", "", normalize(text))


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", normalize(text)) if t]


def digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")
