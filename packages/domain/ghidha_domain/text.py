"""Canonical Arabic text folding, owned by the lowest layer so domain and search agree.

Display text is never normalised. `ghidha_rag.normalize` re-exports these for search fields;
`ghidha_domain.router` uses `match_form` for keyword routing.
"""

from __future__ import annotations

import re
import unicodedata

# Harakat, tanween, shadda, sukun, superscript alef, Quranic marks.
_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"
_ALEF_FORMS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"})
_MATCH_FOLDS = str.maketrans({"ى": "ي", "ة": "ه"})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def to_ascii_digits(text: str) -> str:
    """Convert Arabic-Indic and Persian digits to ASCII so ٨° and 8° match."""
    return text.translate(_DIGITS)


def normalize_arabic(text: str) -> str:
    """Normalise for matching: diacritics, tatweel, alef forms, digits.

    Keeps ى and ة distinct; use `match_form` for the folded match field.
    """
    text = unicodedata.normalize("NFKC", text)
    text = _DIACRITICS.sub("", text).replace(_TATWEEL, "")
    return to_ascii_digits(text.translate(_ALEF_FORMS))


def match_form(text: str) -> str:
    """The aggressive form for the separate match field (ى→ي, ة→ه), lower-cased."""
    return normalize_arabic(text).translate(_MATCH_FOLDS).casefold()
