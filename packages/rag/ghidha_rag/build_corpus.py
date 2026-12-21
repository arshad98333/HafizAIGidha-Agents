"""Build a versioned corpus from the source folder.

    python -m ghidha_rag.build_corpus --source data/sources/gcc_food_law_json --out corpus

Writes corpus/<version>/chunks.jsonl, manifest.json, index.json and synonyms.txt. An
unchanged source hash is skipped, so re-running is cheap. Upload to Azure AI Search is a
separate step (`python -m ghidha_adapters.search_index upload ...`) run by the ingestion job.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from .chunking import chunk_directory, content_hash
from .glossary import build_synonym_map
from .index_schema import index_definition


def build(source: Path, out: Path, version: str | None = None) -> Path:
    files = sorted(source.glob("0[1-9]_*.json"))
    if not files:
        raise SystemExit(f"No profile JSON files in {source}")
    digest = content_hash(files)
    version = version or date.today().strftime("%Y.%m.%d")
    latest = out / "LATEST"
    if latest.exists():
        prev = out / latest.read_text().strip() / "manifest.json"
        if prev.exists() and json.loads(prev.read_text())["source_hash"] == digest:
            print(f"Source unchanged; keeping corpus {latest.read_text().strip()}")
            return out / latest.read_text().strip()
    target = out / version
    target.mkdir(parents=True, exist_ok=True)
    chunks = chunk_directory(source, version)
    with (target / "chunks.jsonl").open("w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(c.model_dump_json() + "\n")
    manifest = {
        "corpus_version": version,
        "source_hash": digest,
        "source_files": [p.name for p in files],
        "chunks": len(chunks),
        "by_jurisdiction": Counter(c.jurisdiction for c in chunks),
        "by_language": Counter(c.language for c in chunks),
        "licence_check": "pending-admin-approval",
        "approved_by": None,
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    (target / "index.json").write_text(json.dumps(index_definition(version), indent=2))
    (target / "synonyms.txt").write_text(build_synonym_map(), encoding="utf-8")
    latest.write_text(version)
    print(f"Corpus {version}: {len(chunks)} chunks -> {target}")
    return target


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=Path("data/sources/gcc_food_law_json"))
    ap.add_argument("--out", type=Path, default=Path("corpus"))
    ap.add_argument("--version")
    ap.add_argument(
        "--check",
        action="store_true",
        help="fail if the committed corpus was not built from the current sources",
    )
    args = ap.parse_args()
    if args.check:
        version = (args.out / "LATEST").read_text().strip()
        manifest = json.loads((args.out / version / "manifest.json").read_text())
        files = sorted(args.source.glob("0[1-9]_*.json"))
        if manifest["source_hash"] != content_hash(files):
            raise SystemExit("corpus is stale: run python -m ghidha_rag.build_corpus")
        print(f"corpus {version} matches sources")
        return
    build(args.source, args.out, args.version)


if __name__ == "__main__":
    main()
