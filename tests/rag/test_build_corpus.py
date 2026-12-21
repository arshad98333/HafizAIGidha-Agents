import json
from pathlib import Path

from ghidha_domain.rule_pack import load_rule_pack
from ghidha_rag.build_corpus import build

ROOT = Path(__file__).resolve().parents[2]


def test_build_writes_versioned_corpus_and_skips_unchanged(tmp_path):
    src = ROOT / "data/sources/gcc_food_law_json"
    target = build(src, tmp_path, "2099.01.01")
    manifest = json.loads((target / "manifest.json").read_text())
    assert manifest["chunks"] > 50 and manifest["licence_check"] == "pending-admin-approval"
    assert (target / "index.json").exists() and (target / "synonyms.txt").read_text()
    again = build(src, tmp_path, "2099.01.02")
    assert again == target  # unchanged hash: no new version


def test_rule_pack_loads_v1_style_json_and_renders_stably(tmp_path):
    (tmp_path / "ae.json").write_text(
        json.dumps(
            {
                "rules": [
                    {"id": "TEMP-002", "text": "Chilled dairy 0-5 C", "jurisdiction": "AE"},
                    {"id": "TEMP-001", "text": "Frozen -18 C", "jurisdiction": "AE"},
                ]
            }
        )
    )
    pack = load_rule_pack(tmp_path)
    assert pack.loaded and pack.ids() == {"TEMP-001", "TEMP-002"}
    assert pack.render().index("TEMP-001") < pack.render().index("TEMP-002")
    assert not load_rule_pack(tmp_path / "missing").loaded
