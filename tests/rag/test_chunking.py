import json
from pathlib import Path

from ghidha_rag.chunking import MAX_CHARS, chunk_directory
from ghidha_rag.index_schema import index_definition

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data/sources/gcc_food_law_json"


def test_all_six_countries_chunked_with_unique_keys():
    chunks = chunk_directory(SRC, "test")
    assert {c.jurisdiction for c in chunks} == {"AE", "SA", "QA", "KW", "OM", "BH"}
    keys = [c.citation_key for c in chunks]
    assert len(keys) == len(set(keys))
    assert len({c.id for c in chunks}) == len(chunks)


def test_chunks_are_bounded_and_keep_parent_pointer():
    for c in chunk_directory(SRC, "test"):
        assert len(c.text) < MAX_CHARS * 1.25, c.citation_key
        assert c.citation_key.startswith(c.parent_key)
        assert c.corpus_version == "test"


def test_display_text_keeps_arabic_as_published():
    uae = next(c for c in chunk_directory(SRC, "test") if c.citation_key == "AE-PROFILE:meta")
    assert "الإمارات العربية المتحدة" in uae.text  # hamza kept in display text
    assert "الامارات" in uae.match_text  # folded in the match field


def test_chunking_is_deterministic():
    a = [c.model_dump() for c in chunk_directory(SRC, "v")]
    b = [c.model_dump() for c in chunk_directory(SRC, "v")]
    assert a == b


def test_index_definition_uses_arabic_analyzer_and_vectors():
    d = index_definition("2026.12.21")
    fields = {f["name"]: f for f in d["fields"]}
    assert fields["text"]["analyzer"] == "ar.microsoft"
    assert fields["text_vector"]["dimensions"] == 3072
    assert d["name"] == "legal-corpus-2026-12-21"
    json.dumps(d)
