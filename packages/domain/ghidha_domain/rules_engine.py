"""Deterministic cold-chain rules engine. The only code that produces a shipment outcome.

Thresholds come from GSO 150-1 / 150-2 storage conditions (chilled 0-5 °C, frozen ≤ -18 °C)
plus excursion tolerances that are PLACEHOLDERS awaiting domain-expert sign-off
(`THRESHOLDS_SIGNED_OFF = False`). When v1's `domain/rules_engine.py` is ported, replace
the catalog and keep the tests.

Precedence: insufficient_data > reject > hold > accept.
"""

from __future__ import annotations

import itertools
import random
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

THRESHOLDS_SIGNED_OFF = False
Outcome = Literal["accept", "hold", "reject", "insufficient_data"]
PRECEDENCE: dict[str, int] = {"accept": 0, "hold": 1, "reject": 2, "insufficient_data": 3}


class Product(BaseModel):
    id: str
    name_en: str
    name_ar: str
    regime: Literal["chilled", "frozen"]
    min_c: float
    max_c: float
    hold_peak_margin_c: float  # peak up to max_c + margin, briefly → hold
    hold_minutes: int  # cumulative minutes above max_c tolerated for a hold
    reject_minutes: int  # beyond this → reject
    min_shelf_life_fraction: float = 0.5  # GCC practice; confirm per authority
    required_evidence: list[str] = Field(default_factory=list)
    standard: str = "GSO 150-1"


CATALOG: dict[str, Product] = {
    p.id: p
    for p in [
        Product(
            id="chilled_dairy",
            name_en="Chilled dairy (milk, yogurt, laban)",
            name_ar="ألبان مبردة (حليب، زبادي، لبن)",
            regime="chilled",
            min_c=0,
            max_c=5,
            hold_peak_margin_c=3,
            hold_minutes=30,
            reject_minutes=120,
            required_evidence=["temperature_log", "manifest", "health_certificate"],
        ),
        Product(
            id="chilled_meat",
            name_en="Chilled meat",
            name_ar="لحوم مبردة",
            regime="chilled",
            min_c=0,
            max_c=4,
            hold_peak_margin_c=2,
            hold_minutes=20,
            reject_minutes=60,
            required_evidence=["temperature_log", "manifest", "health_certificate", "halal_certificate"],
        ),
        Product(
            id="chilled_poultry",
            name_en="Chilled poultry",
            name_ar="دواجن مبردة",
            regime="chilled",
            min_c=0,
            max_c=4,
            hold_peak_margin_c=2,
            hold_minutes=20,
            reject_minutes=60,
            required_evidence=["temperature_log", "manifest", "health_certificate", "halal_certificate"],
        ),
        Product(
            id="frozen_meat",
            name_en="Frozen meat",
            name_ar="لحوم مجمدة",
            regime="frozen",
            min_c=-40,
            max_c=-18,
            hold_peak_margin_c=3,
            hold_minutes=60,
            reject_minutes=240,
            standard="GSO 150-2",
            required_evidence=["temperature_log", "manifest", "health_certificate", "halal_certificate"],
        ),
        Product(
            id="frozen_fish",
            name_en="Frozen fish and seafood",
            name_ar="أسماك مجمدة",
            regime="frozen",
            min_c=-40,
            max_c=-18,
            hold_peak_margin_c=3,
            hold_minutes=60,
            reject_minutes=240,
            standard="GSO 150-2",
            required_evidence=["temperature_log", "manifest", "health_certificate"],
        ),
    ]
}
JURISDICTIONS = ("AE", "SA", "QA", "KW", "OM", "BH")


class Reading(BaseModel):
    at: datetime
    temp_c: float


class Shipment(BaseModel):
    product: str
    jurisdiction: str
    readings: list[Reading] = Field(default_factory=list)
    production_date: date | None = None
    expiry_date: date | None = None
    arrival_date: date | None = None
    documents: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    rule_id: str
    outcome: Outcome
    detail: str


class Assessment(BaseModel):
    outcome: Outcome
    rule_ids: list[str]
    findings: list[Finding]
    peak_c: float | None = None
    minutes_out_of_range: int = 0
    shelf_life_fraction: float | None = None
    thresholds_signed_off: bool = THRESHOLDS_SIGNED_OFF
    engine_version: str = "rules-2026.12.21"


def _minutes_out(readings: list[Reading], p: Product) -> int:
    total = 0.0
    for a, b in itertools.pairwise(readings):
        if a.temp_c > p.max_c or a.temp_c < p.min_c:
            total += (b.at - a.at).total_seconds() / 60
    return round(total)


def assess(s: Shipment, max_gap_minutes: int = 30, min_readings: int = 6) -> Assessment:
    findings: list[Finding] = []
    p = CATALOG.get(s.product)
    if p is None:
        f = Finding(
            rule_id="DATA-PRODUCT", outcome="insufficient_data", detail=f"Unknown product '{s.product}'."
        )
        return Assessment(outcome="insufficient_data", rule_ids=[f.rule_id], findings=[f])
    if s.jurisdiction not in JURISDICTIONS:
        findings.append(
            Finding(
                rule_id="DATA-JURISDICTION",
                outcome="insufficient_data",
                detail=f"Unknown jurisdiction '{s.jurisdiction}'.",
            )
        )
    readings = sorted(s.readings, key=lambda r: r.at)
    peak = max((r.temp_c for r in readings), default=None)
    minutes = 0
    if len(readings) < min_readings:
        findings.append(
            Finding(
                rule_id="DATA-01",
                outcome="insufficient_data",
                detail=f"{len(readings)} temperature readings; need {min_readings}.",
            )
        )
    else:
        gaps = [(b.at - a.at).total_seconds() / 60 for a, b in itertools.pairwise(readings)]
        if max(gaps) > max_gap_minutes:
            findings.append(
                Finding(
                    rule_id="DATA-02",
                    outcome="insufficient_data",
                    detail=f"Logger gap of {max(gaps):.0f} min (limit {max_gap_minutes}).",
                )
            )
        if any(r.temp_c < -60 or r.temp_c > 60 for r in readings):
            findings.append(
                Finding(
                    rule_id="SENSOR-01",
                    outcome="insufficient_data",
                    detail="Reading outside the physical range; possible sensor fault.",
                )
            )
        minutes = _minutes_out(readings, p)
        rid = "TEMP-CHILL" if p.regime == "chilled" else "TEMP-FROZEN"
        assert peak is not None
        if peak > p.max_c + p.hold_peak_margin_c or minutes > p.reject_minutes:
            findings.append(
                Finding(
                    rule_id=f"{rid}-03",
                    outcome="reject",
                    detail=f"Peak {peak:.1f} °C, {minutes} min above {p.max_c} °C.",
                )
            )
        elif minutes > p.hold_minutes or peak > p.max_c:
            findings.append(
                Finding(
                    rule_id=f"{rid}-02",
                    outcome="hold",
                    detail=f"Excursion: peak {peak:.1f} °C, {minutes} min above {p.max_c} °C.",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id=f"{rid}-01",
                    outcome="accept",
                    detail=f"Within {p.min_c}..{p.max_c} °C throughout ({p.standard}).",
                )
            )
    fraction = None
    if s.production_date and s.expiry_date and s.arrival_date:
        total = (s.expiry_date - s.production_date).days
        left = (s.expiry_date - s.arrival_date).days
        fraction = left / total if total > 0 else 0.0
        if left < 0:
            findings.append(Finding(rule_id="EXP-02", outcome="reject", detail="Expired before arrival."))
        elif fraction < p.min_shelf_life_fraction:
            findings.append(
                Finding(
                    rule_id="EXP-01",
                    outcome="hold",
                    detail=f"{fraction:.0%} shelf life left on arrival; "
                    f"minimum {p.min_shelf_life_fraction:.0%}.",
                )
            )
    else:
        findings.append(
            Finding(
                rule_id="EXP-00",
                outcome="insufficient_data",
                detail="Production, expiry or arrival date missing.",
            )
        )
    outcome: Outcome = max((f.outcome for f in findings), key=lambda o: PRECEDENCE[o])
    return Assessment(
        outcome=outcome,
        rule_ids=[f.rule_id for f in findings],
        findings=findings,
        peak_c=peak,
        minutes_out_of_range=minutes,
        shelf_life_fraction=fraction,
    )


Fault = Literal[
    "none", "warm_excursion", "severe_excursion", "logger_gap", "sensor_fault", "short_shelf_life", "expired"
]


def simulate(product: str, jurisdiction: str, fault: Fault, seed: int) -> tuple[Shipment, Assessment]:
    """FR-2: the same inputs always give the same shipment and outcome. No model call."""
    rng = random.Random(f"{product}|{jurisdiction}|{fault}|{seed}")
    p = CATALOG[product]
    base = (p.min_c + p.max_c) / 2 if p.regime == "chilled" else p.max_c - 4
    start = datetime(2026, 12, 1, 6, 0)
    readings = [
        Reading(at=start + timedelta(minutes=15 * i), temp_c=round(base + rng.uniform(-0.8, 0.8), 1))
        for i in range(48)
    ]
    if fault == "warm_excursion":
        for r in readings[20:24]:
            r.temp_c = round(p.max_c + rng.uniform(0.5, 1.5), 1)
    elif fault == "severe_excursion":
        for r in readings[10:30]:
            r.temp_c = round(p.max_c + p.hold_peak_margin_c + rng.uniform(1, 4), 1)
    elif fault == "logger_gap":
        readings = readings[:20] + readings[26:]
    elif fault == "sensor_fault":
        readings[15].temp_c = 99.9
    prod = date(2026, 11, 20)
    exp = date(2027, 1, 20)
    arr = date(2026, 12, 1)
    if fault == "short_shelf_life":
        exp = date(2026, 12, 10)
    elif fault == "expired":
        exp = date(2026, 11, 28)
    shipment = Shipment(
        product=product,
        jurisdiction=jurisdiction,
        readings=readings,
        production_date=prod,
        expiry_date=exp,
        arrival_date=arr,
        documents=list(p.required_evidence),
    )
    return shipment, assess(shipment)
