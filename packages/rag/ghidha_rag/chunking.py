"""Turn the six GCC country law profiles into citation-keyed chunks.

Structure-aware: one chunk per top-level section of a profile, split by sub-key when a
section is larger than the target size. Each child keeps a pointer to its parent section.
Citation keys look like `AE-PROFILE:import_clearance` or
`SA-PROFILE:legal_framework.primary_law`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ghidha_ports.models import Chunk

from .normalize import detect_language, match_form

MAX_CHARS = 2800  # ~700 tokens; the plan targets 300-800 tokens per chunk
SKIP_SECTIONS = {"official_sources"}  # kept as metadata, not as passages

TOPIC_RULES: dict[str, tuple[str, ...]] = {
    "temperature": ("temperature", "°c", " c ", "chill", "frozen", "-18", "0-5", "cold"),
    "expiry": ("expir", "shelf life", "shelf-life", "date mark", "gso 150"),
    "labelling": ("label", "gso 9", "allergen"),
    "recall": ("recall", "withdraw"),
    "import": ("import", "consignment", "border", "clearance", "customs"),
    "halal": ("halal", "slaughter"),
    "penalties": ("penalt", "fine", "imprison", "closure", "offence"),
    "registration": ("registr", "licen", "approval", "notification"),
    "additives": ("additive", "contaminant", "residue", "sweetener", "pesticide"),
    "hygiene": ("hygiene", "haccp", "self-control", "premises"),
}


def _humanise(key: str) -> str:
    return key.replace("_", " ").strip().capitalize()


def render(value: Any, indent: int = 0) -> str:
    """Render nested JSON as readable, indented text (no braces, no quotes)."""
    pad = "  " * indent
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}{_humanise(k)}:")
                lines.append(render(v, indent + 1))
            else:
                lines.append(f"{pad}{_humanise(k)}: {v}")
        return "\n".join(line for line in lines if line.strip())
    if isinstance(value, list):
        lines = []
        for item in value:
            if isinstance(item, dict):
                body = render(item, indent + 1).lstrip()
                lines.append(f"{pad}- {body}")
            else:
                lines.append(f"{pad}- {item}")
        return "\n".join(lines)
    return f"{pad}{value}"


def topics_for(text: str) -> list[str]:
    low = f" {text.lower()} "
    return [t for t, keys in TOPIC_RULES.items() if any(k in low for k in keys)]


Piece = tuple[str, Any, list[str]]  # (citation sub-path, value, JSON paths it covers)


def _split_list(key: str, items: list[Any], jbase: str) -> list[Piece]:
    """Split a long list into groups that each fit MAX_CHARS; record covered indices."""
    groups: list[Piece] = []
    current: list[Any] = []
    idx: list[int] = []
    size = 0
    for i, item in enumerate(items):
        n = len(render(item))
        if current and size + n > MAX_CHARS:
            groups.append((f"{key}#{len(groups) + 1}", current, [f"{jbase}[{k}]" for k in idx]))
            current, idx, size = [], [], 0
        current.append(item)
        idx.append(i)
        size += n
    if current:
        groups.append(
            (f"{key}#{len(groups) + 1}" if groups else key, current, [f"{jbase}[{k}]" for k in idx])
        )
    return groups


def _pieces(section: str, value: Any, jbase: str | None = None) -> list[Piece]:
    """Return (sub_path, value, covered JSON paths) pieces, splitting when too large.

    The covered JSON paths are provenance: an answer cited with a chunk key can be traced to
    the exact items in the source file (and evaluated against JSON-path ground truth)."""
    jbase = jbase if jbase is not None else section
    if len(render(value)) <= MAX_CHARS:
        return [(section, value, [jbase])]
    out: list[Piece] = []
    if isinstance(value, dict):
        group: dict[str, Any] = {}
        size = 0

        def flush() -> None:
            nonlocal group, size
            if group:
                keys = list(group)
                path = f"{section}.{keys[0]}" if len(keys) == 1 else f"{section}#{len(out) + 1}"
                out.append((path, group, [f"{jbase}.{k}" for k in keys]))
            group, size = {}, 0

        for k, v in value.items():
            n = len(render({k: v}))
            if n > MAX_CHARS:
                flush()
                path = f"{section}.{k}"
                if isinstance(v, list):
                    out.extend((p, {k: grp}, cov) for p, grp, cov in _split_list(path, v, f"{jbase}.{k}"))
                else:
                    out.extend(_pieces(path, v, f"{jbase}.{k}"))
                continue
            if group and size + n > MAX_CHARS:
                flush()
            group[k] = v
            size += n
        flush()
        return out
    if isinstance(value, list):
        return _split_list(section, value, jbase)
    return [(section, value, [jbase])]


def covers(json_paths: list[str], target: str) -> bool:
    """True if a chunk covering `json_paths` contains (part of) the item at `target`."""
    for p in json_paths:
        if target == p or target.startswith(p + ".") or target.startswith(p + "["):
            return True
        if p.startswith(target + ".") or p.startswith(target + "["):  # target spans chunks
            return True
    return False


def _instrument(profile: dict[str, Any]) -> str:
    law = profile.get("legal_framework", {}).get("primary_law", {})
    return str(law.get("citation") or "Country food-law profile")


def _effective(profile: dict[str, Any]) -> str | None:
    meta = profile.get("meta", {})
    value = meta.get("data_current_as_of") or meta.get("compiled_on")
    return str(value) if value else None


def _doc_id(key: str) -> str:
    # AI Search keys allow letters, digits, _ - = only.
    return re.sub(r"[^A-Za-z0-9_\-=]", "_", key) + "-" + hashlib.sha1(key.encode()).hexdigest()[:8]


def chunk_profile(profile: dict[str, Any], source_file: str, corpus_version: str) -> list[Chunk]:
    meta = profile["meta"]
    cc = meta["iso_3166_1_alpha_2"]
    country = meta["country"]
    country_ar = meta.get("country_arabic", "")
    sources = profile.get("official_sources") or []
    source_url = sources[0]["url"] if sources and isinstance(sources[0], dict) else None
    instrument = _instrument(profile)
    confidence = meta.get("verification", {}).get("overall_confidence")
    chunks: list[Chunk] = []
    for section, value in profile.items():
        if section in SKIP_SECTIONS:
            continue
        for path, piece, covered in _pieces(section, value):
            key = f"{cc}-PROFILE:{path}"
            title = f"{country} ({country_ar}) · {_humanise(path.replace('.', ' › '))}"
            body = render(piece)
            text = f"{title}\n{body}"
            chunks.append(
                Chunk(
                    id=_doc_id(key),
                    citation_key=key,
                    parent_key=f"{cc}-PROFILE:{section}",
                    jurisdiction=cc,
                    instrument=instrument,
                    section=section,
                    title=title,
                    text=text,
                    match_text=match_form(text),
                    language=detect_language(body),
                    topics=topics_for(text),
                    effective_date=_effective(profile),
                    source_url=source_url,
                    source_file=source_file,
                    corpus_version=corpus_version,
                    confidence=confidence,
                    json_paths=covered,
                )
            )
    return chunks


def chunk_directory(directory: Path, corpus_version: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.glob("0[1-9]_*.json")):
        profile = json.loads(path.read_text(encoding="utf-8"))
        chunks.extend(chunk_profile(profile, path.name, corpus_version))
    return chunks


def content_hash(paths: Iterable[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()
