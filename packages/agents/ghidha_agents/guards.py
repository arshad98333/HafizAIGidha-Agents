"""Input and output guards: pure code, tested in CI."""

from __future__ import annotations

import re

MAX_QUESTION_CHARS = 2000

_PII: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("EMIRATES_ID", re.compile(r"\b784-?\d{4}-?\d{7}-?\d\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("PHONE", re.compile(r"(?<!\w)\+?\d[\d\s-]{7,}\d(?!\w)")),
]

# Disposition wording an advisory answer must not contain (EN + AR).
_DISPOSITION = re.compile(
    r"\b(you (can|may|should) (safely )?(release|accept|approve)|"
    r"(safe|ok|okay|fine) to (release|accept)|"
    r"(release|accept|approve) (the|this) (shipment|consignment|batch|load)|"
    r"recommend(ed)? (releasing|release|acceptance|accepting))\b"
    r"|يمكن(كم)? (الإفراج|الافراج|قبول)|ننصح ب(الإفراج|الافراج|قبول)|(افرجوا|اقبلوا) (عن )?الشحنة",
    re.I,
)
# Negation or a neutral frame just before the phrase ("whether to release ...").
_NEGATED = re.compile(
    r"\b(not|cannot|can't|never|no|whether|if|before|decides?|decision|officer)\b"
    r"|لا |ليس|لن |قبل |قرار",
    re.I,
)

CITATION = re.compile(r"\[((?:[A-Z]{2}-[A-Z]+|RULE):[^\]\s]+)\]")


def redact_pii(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    for label, pattern in _PII:
        if pattern.search(text):
            found.append(label)
            text = pattern.sub(f"[{label}]", text)
    return text, found


def recommends_disposition(answer: str) -> bool:
    for m in _DISPOSITION.finditer(answer):
        window = answer[max(0, m.start() - 30) : m.start()]
        if not _NEGATED.search(window):
            return True
    return False


def citations(answer: str) -> list[str]:
    return list(dict.fromkeys(CITATION.findall(answer)))


def wrap_untrusted(text: str) -> str:
    """Untrusted text goes only inside a marked data block; closing tags are neutralised."""
    return "<data>\n" + text.replace("</data>", "</ data>") + "\n</data>"
