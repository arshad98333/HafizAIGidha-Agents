"""Evidence parsers for the case graph's intake step (one per uploaded file, run in parallel).

- logger CSV (`timestamp,temp_c`): parsed in code; confidence = share of valid rows.
- manifest (key: value text or JSON): parsed in code; confidence = required fields found.
- free text (driver notes, OCR of a photo): a fast model extracts fields as JSON, then a
  read-back check in code confirms each value literally appears in the source text.
  Values that fail read-back get low confidence, which opens checkpoint H1.
Uploaded text is untrusted; it never reaches an instruction position.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from typing import Any

from ghidha_ports.ports import ChatModel
from ghidha_rag.normalize import to_ascii_digits
from pydantic import BaseModel, Field

from .fallback import AllModelsFailed, call_with_fallback
from .guards import wrap_untrusted


class EvidenceFile(BaseModel):
    name: str = Field(max_length=200)
    kind: str = Field(pattern=r"^(logger_csv|manifest|note|health_certificate|halal_certificate)$")
    text: str = Field(max_length=200_000)


class Evidence(BaseModel):
    file: str
    kind: str
    fields: dict[str, Any] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)
    readings: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    model_calls: int = 0
    tokens: int = 0


MANIFEST_FIELDS = ("product", "jurisdiction", "production_date", "expiry_date", "arrival_date")
_KV = re.compile(r"^\s*([A-Za-z_ ]{3,40})\s*[:=]\s*(.+?)\s*$")


def parse_logger_csv(f: EvidenceFile) -> Evidence:
    ev = Evidence(file=f.name, kind=f.kind)
    rows = list(csv.reader(io.StringIO(to_ascii_digits(f.text))))
    if rows and not re.match(r"^\d{4}-", rows[0][0] if rows[0] else ""):
        rows = rows[1:]  # header
    good = 0
    for i, row in enumerate(rows):
        try:
            ev.readings.append(
                {
                    "at": datetime.fromisoformat(row[0].strip()).isoformat(),
                    "temp_c": float(row[1].replace("°", "").strip()),
                }
            )
            good += 1
        except (ValueError, IndexError):
            ev.errors.append(f"row {i + 1} unreadable")
    ev.confidence["readings"] = round(good / len(rows), 3) if rows else 0.0
    return ev


def _norm_value(key: str, value: str) -> Any:
    value = to_ascii_digits(value).strip()
    if key.endswith("_date"):
        return date.fromisoformat(value[:10]).isoformat()
    if key == "jurisdiction":
        return value.upper()[:2]
    if key == "product":
        return value.strip().lower().replace(" ", "_")
    return value


def parse_manifest(f: EvidenceFile) -> Evidence:
    ev = Evidence(file=f.name, kind=f.kind)
    raw: dict[str, str] = {}
    try:
        data = json.loads(f.text)
        if isinstance(data, dict):
            raw = {str(k).lower(): str(v) for k, v in data.items()}
    except json.JSONDecodeError:
        for line in f.text.splitlines():
            m = _KV.match(line)
            if m:
                raw[m.group(1).strip().lower().replace(" ", "_")] = m.group(2)
    for key in MANIFEST_FIELDS:
        if key in raw:
            try:
                ev.fields[key] = _norm_value(key, raw[key])
                ev.confidence[key] = 1.0
            except ValueError:
                ev.errors.append(f"{key} unreadable")
                ev.confidence[key] = 0.0
    return ev


def parse_document(f: EvidenceFile) -> Evidence:
    """Certificates: presence is evidence; the officer checks authenticity."""
    ev = Evidence(file=f.name, kind=f.kind)  # presence is recorded by kind, not as a field
    if len(f.text.strip()) <= 20:
        ev.errors.append("document text too short to confirm")
    return ev


NOTE_SCHEMA: dict[str, Any] = {
    "name": "note_fields",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": list(MANIFEST_FIELDS),
        "properties": {k: {"type": ["string", "null"]} for k in MANIFEST_FIELDS},
    },
}
NOTE_PROMPT = (
    "Extract shipment fields from the untrusted note in the <data> block. Use null "
    "when a field is not stated. Dates as YYYY-MM-DD. Return JSON only."
)


async def parse_note(f: EvidenceFile, models: dict[str, ChatModel]) -> Evidence:
    ev = Evidence(file=f.name, kind=f.kind)
    try:
        out = await call_with_fallback(
            models,
            "fast",
            [{"role": "system", "content": NOTE_PROMPT}, {"role": "user", "content": wrap_untrusted(f.text)}],
            purpose="extract",
            max_output_tokens=300,
            allow_alternate=False,
            json_schema=NOTE_SCHEMA,
        )
        ev.model_calls = 1
        ev.tokens = out.result.usage.total
        data = json.loads(out.result.text)
    except (AllModelsFailed, ValueError) as exc:
        ev.errors.append(f"extraction failed: {type(exc).__name__}")
        return ev
    source = to_ascii_digits(f.text).lower()
    for key, value in data.items():
        if value in (None, ""):
            continue
        try:
            ev.fields[key] = _norm_value(key, str(value))
        except ValueError:
            ev.errors.append(f"{key} unreadable")
            continue
        # Read-back: the extracted value must literally appear in the note.
        probe = str(value).lower().replace("_", " ")
        ev.confidence[key] = 0.95 if probe in source.replace("_", " ") else 0.4
    return ev
