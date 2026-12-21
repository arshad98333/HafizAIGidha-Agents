"""Build a clean, shareable release zip of the repo.

The working tree holds caches, local tooling and internal planning notes that do not
belong in a release. This script copies only source, tests, evals, infra and the
reviewer-facing docs into dist/ghidha-v2-<date>.zip.

    uv run python scripts/make_release.py            # build the zip
    uv run python scripts/make_release.py --list     # print what would be included
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

# Directory names skipped wherever they appear.
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "dist",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".vscode", ".idea", ".azure", ".claude",
}

# Paths (relative, POSIX style) skipped at any depth. Glob patterns allowed.
EXCLUDED_PATHS = [
    "CLAUDE.md",                              # coding-agent instructions, internal
    "docs/archive",                           # v1 documents, superseded
    "docs/HAFIZAL-GHIDHA_v2_build_plan.md",   # internal planning document
    "evals/results/*.json",                   # local run output; committed runs live in evals/evidence
    "*.py[cod]",
    ".coverage",
    ".DS_Store",
    "Thumbs.db",
]

# Secrets: never shipped, checked separately so a pattern change cannot leak them.
SECRET_PATTERNS = [".env", ".env.*", "*.pem", "*.key", "*.pfx", "local.settings.json"]
SECRET_ALLOW = {".env.example"}


def _matches(rel: str, patterns: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    for pat in patterns:
        if rel == pat or rel.startswith(pat + "/"):
            return True
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(name, pat):
            return True
    return False


def is_secret(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name not in SECRET_ALLOW and _matches(rel, SECRET_PATTERNS)


def included_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(ROOT.rglob("*")):
        rel_parts = path.relative_to(ROOT).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts):
            continue
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if _matches(rel, EXCLUDED_PATHS) or is_secret(rel):
            continue
        files.append(path)
    return files


def build(files: list[Path]) -> Path:
    DIST.mkdir(exist_ok=True)
    out = DIST / f"ghidha-v2-{dt.date.today():%Y%m%d}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, Path("ghidha-v2") / path.relative_to(ROOT))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="print included files and exit")
    args = ap.parse_args()

    files = included_files()
    leaked = [f for f in files if is_secret(f.relative_to(ROOT).as_posix())]
    if leaked:  # defensive: should be impossible
        print("refusing to build, secret-like files included:", *leaked, sep="\n  ")
        return 1
    if args.list:
        for f in files:
            print(f.relative_to(ROOT).as_posix())
        print(f"\n{len(files)} files")
        return 0
    out = build(files)
    size_kb = out.stat().st_size / 1024
    print(f"wrote {out.relative_to(ROOT)} ({len(files)} files, {size_kb:,.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
