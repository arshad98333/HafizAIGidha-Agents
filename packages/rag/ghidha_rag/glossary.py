"""Bilingual cold-chain glossary.

Used three ways: query expansion in the local retriever, the Azure AI Search synonym
map (`build_synonym_map`), and as a hint list in the query-rewrite prompt. Native
Arabic-speaking QA staff own this list; add dialect forms here, not in code.
"""

from __future__ import annotations

import re

from .normalize import match_form

# Arabic (MSA and Gulf forms) -> English search terms.
AR_TO_EN: dict[str, tuple[str, ...]] = {
    "درجة الحرارة": ("temperature",),
    "حرارة": ("temperature",),
    "حار": ("temperature", "warm", "chilled 0-5 C"),
    "دافئ": ("temperature", "warm", "chilled 0-5 C"),
    "تبريد": ("chilled", "cold chain", "temperature"),
    "مبرد": ("chilled", "0-5 C"),
    "مجمد": ("frozen", "-18 C"),
    "تجميد": ("frozen",),
    "سلسلة التبريد": ("cold chain",),
    "صلاحية": ("expiry", "expiration", "shelf life"),
    "تاريخ الانتهاء": ("expiry", "expiration date"),
    "انتهاء": ("expiry",),
    "ملصق": ("labelling", "label"),
    "بطاقة": ("labelling", "label"),
    "البطاقة الغذائية": ("labelling", "label"),
    "استيراد": ("import", "import clearance"),
    "مستورد": ("importer", "import"),
    "تخليص": ("clearance", "import clearance"),
    "شحنة": ("consignment", "shipment"),
    "إرسالية": ("consignment",),
    "حلال": ("halal",),
    "ذبح": ("slaughter", "halal"),
    "سحب": ("recall", "withdrawal"),
    "استرجاع": ("recall",),
    "غرامة": ("penalty", "fine"),
    "عقوبة": ("penalty", "penalties"),
    "مخالفة": ("violation", "offence", "penalty"),
    "عقوبات": ("penalty", "penalties"),
    "مخالفات": ("violation", "offence", "penalty"),
    "غرامات": ("penalty", "fine"),
    "تسجيل": ("registration",),
    "ترخيص": ("licence", "license"),
    "مضافات": ("additives",),
    "لحوم": ("meat",),
    "لحم": ("meat",),
    "دواجن": ("poultry",),
    "دجاج": ("poultry", "chicken"),
    "أسماك": ("fish", "seafood"),
    "سمك": ("fish", "seafood"),
    "حليب": ("milk", "dairy"),
    "لبن": ("milk", "dairy", "yogurt"),
    "زبادي": ("yogurt", "dairy"),
    "روب": ("yogurt", "dairy"),
    "ألبان": ("dairy", "milk"),
    "بيض": ("eggs",),
    "قبول": ("accept", "release"),
    "رفض": ("reject",),
    "إتلاف": ("destruction", "destroy"),
    "إعادة تصدير": ("re-export",),
    "تفتيش": ("inspection",),
    "عينة": ("sampling", "sample"),
    "شهادة صحية": ("health certificate",),
    "شهادة": ("certificate",),
    "تتبع": ("traceability",),
    "هيئة الغذاء والدواء": ("SFDA",),
    "بلدية دبي": ("Dubai Municipality",),
    "الهيئة العامة للغذاء": ("food authority",),
    "مواصفة": ("standard", "GSO"),
    "خليجية": ("GSO", "GCC"),
}

# English expansions toward the corpus's regulatory vocabulary.
EN_TO_EN: dict[str, tuple[str, ...]] = {
    "yogurt": ("milk products", "dairy", "perishable"),
    "yoghurt": ("milk products", "dairy", "perishable"),
    "laban": ("milk products", "dairy"),
    "cheese": ("milk products", "dairy"),
    "dairy": ("milk products",),
    "warm": ("temperature", "chilled 0-5 C", "perishable"),
    "temperature": ("chilled", "frozen", "0-5 C", "-18 C"),
    "cold chain": ("chilled", "frozen", "temperature"),
    "chilled": ("0-5 C", "perishable"),
    "frozen": ("-18 C",),
    "thawed": ("frozen", "-18 C"),
    "shipment": ("consignment", "import"),
    "accept": ("import clearance", "release"),
    "expiry": ("expiration", "GSO 150", "shelf life"),
    "expire": ("expiration", "GSO 150"),
    "shelf life": ("expiration", "GSO 150"),
    "fine": ("penalty", "penalties"),
    "chicken": ("poultry",),
    "seafood": ("fish",),
    "label": ("labelling", "GSO 9"),
    "recall": ("withdrawal",),
    "documents": ("certificate", "import clearance"),
}

# Places -> ISO 3166-1 alpha-2. Match form keys so Arabic spelling variants fold together.
_PLACES: dict[str, str] = {
    "uae": "AE",
    "emirates": "AE",
    "dubai": "AE",
    "abu dhabi": "AE",
    "sharjah": "AE",
    "ajman": "AE",
    "fujairah": "AE",
    "ras al khaimah": "AE",
    "jebel ali": "AE",
    "الامارات": "AE",
    "دبي": "AE",
    "ابوظبي": "AE",
    "ابو ظبي": "AE",
    "الشارقه": "AE",
    "عجمان": "AE",
    "saudi": "SA",
    "ksa": "SA",
    "riyadh": "SA",
    "jeddah": "SA",
    "dammam": "SA",
    "sfda": "SA",
    "السعوديه": "SA",
    "الرياض": "SA",
    "جده": "SA",
    "الدمام": "SA",
    "qatar": "QA",
    "doha": "QA",
    "قطر": "QA",
    "الدوحه": "QA",
    "kuwait": "KW",
    "الكويت": "KW",
    "oman": "OM",
    "muscat": "OM",
    "عمان": "OM",
    "مسقط": "OM",
    "bahrain": "BH",
    "manama": "BH",
    "البحرين": "BH",
    "المنامه": "BH",
}
PLACES: dict[str, str] = {match_form(k): v for k, v in _PLACES.items()}


def expand_query(text: str) -> list[str]:
    """English expansions for Arabic terms found in `text` (match-form comparison)."""
    norm = match_form(text)
    out: list[str] = []
    for ar, en in AR_TO_EN.items():
        if match_form(ar) in norm:
            out.extend(en)
    for term in [*list(out), norm]:
        for en_term, more in EN_TO_EN.items():
            if re.search(rf"\b{re.escape(en_term)}", term.casefold()):
                out.extend(more)
    return list(dict.fromkeys(out))


def detect_jurisdictions(text: str) -> list[str]:
    norm = f" {match_form(text)} "
    found = [code for place, code in PLACES.items() if place in norm]
    return list(dict.fromkeys(found))


def build_synonym_map() -> str:
    """Solr-format rules for an Azure AI Search synonym map (one-way Arabic => English)."""
    lines = []
    for ar, en in AR_TO_EN.items():
        lines.append(f"{match_form(ar)} => {match_form(ar)}, {', '.join(en)}")
    return "\n".join(lines)


_DOMAIN = re.compile(
    r"\b(food|foods|import|export|shipment|consignment|cargo|cold.?chain|chill|frozen|freez|"
    r"temperature|expir|shelf|label|halal|recall|penalt|fine|law|regulat|standard|gso|codex|"
    r"sfda|moccae|adafsa|authority|ministry|licen|registr|certificat|inspect|customs|clearance|"
    r"meat|poultry|chicken|fish|seafood|dairy|milk|yogh?urt|cheese|egg|produce|additive|"
    r"contaminant|pesticide|hygiene|haccp|logger|warehouse|truck|reefer)",
    re.I,
)


def in_scope(text: str) -> bool:
    """Cheap code check that a question is about GCC food compliance (no model call).
    Arabic and mixed questions are also classified by the `understand` model."""
    return bool(_DOMAIN.search(text) or expand_query(text) or detect_jurisdictions(text))
