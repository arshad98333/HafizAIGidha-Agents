"""Arabic normalisation for search fields only.

Display text is never normalised: it stays exactly as published. These functions
produce the `match` fields that BM25 and the local retriever index.
"""

from __future__ import annotations

import re
from typing import Literal

from ghidha_domain.text import match_form, normalize_arabic, to_ascii_digits

__all__ = ["arabic_ratio", "detect_language", "match_form", "normalize_arabic", "to_ascii_digits"]

_ARABIC_CHAR = re.compile(r"[\u0600-\u06FF]")
_TOKEN = re.compile(r"[\w°]+", re.UNICODE)


def arabic_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if _ARABIC_CHAR.match(c)) / len(letters)


def detect_language(text: str) -> Literal["ar", "en", "mixed"]:
    """Return 'ar', 'en' or 'mixed' from the share of Arabic letters."""
    ratio = arabic_ratio(text)
    if ratio >= 0.8:
        return "ar"
    if ratio <= 0.05:
        return "en"
    return "mixed"


def _stem_en(tok: str) -> str:
    """Very light English stemming: plurals and common verb endings."""
    for suffix, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 4 and not tok.endswith("ss"):
            return tok[: -len(suffix)] + keep
    return tok


_AR_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال")


def tokens(text: str) -> list[str]:
    """Tokenise the match form; strip common Arabic clitic prefixes (light stemming)."""
    out: list[str] = []
    for tok in _TOKEN.findall(match_form(text)):
        if _ARABIC_CHAR.match(tok):
            for p in _AR_PREFIXES:
                if tok.startswith(p) and len(tok) - len(p) >= 2:
                    tok = tok[len(p) :]
                    break
        elif tok.isascii() and tok.isalpha():
            tok = _stem_en(tok)
        if len(tok) > 1 or tok.isdigit():
            out.append(tok)
    return out
