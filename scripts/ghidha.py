#!/usr/bin/env python3
"""One command for ghidha-v2 on Windows, macOS and Linux (no make, no bash needed).

    uv run python scripts/ghidha.py            # clean + check (lint, format, types, tests, corpus)
    uv run python scripts/ghidha.py eval       # offline evals + regression gates vs baselines
    uv run python scripts/ghidha.py golden     # 1,000-question golden eval (~6 min) + report
    uv run python scripts/ghidha.py up         # local stack with Docker Compose
    uv run python scripts/ghidha.py clean      # caches and bytecode only; never source or data

Each step runs with this interpreter (`sys.executable`), so `uv run` picks the project venv.
The first failing step stops the run and its exit code is returned.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
CACHE_DIRS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache")
SKIP = {".venv", "node_modules", ".git"}
OFFLINE_ENV = {"GHIDHA_AUTH_DISABLED": "true"}  # local runs use dev identity headers


class StepFailed(Exception):
    def __init__(self, code: int) -> None:
        self.code = code


def run(*args: str, env: dict[str, str] | None = None) -> None:
    print(f"\n$ {' '.join(args)}", flush=True)
    code = subprocess.run(args, cwd=ROOT, env={**os.environ, **(env or {})}, check=False).returncode
    if code:
        raise StepFailed(code)


def latest(pattern: str) -> str:
    runs = sorted((ROOT / "evals/results").glob(pattern), key=lambda p: p.stat().st_mtime)
    if not runs:
        raise SystemExit(f"no evals/results/{pattern}; the eval step above should have written one")
    return str(runs[-1].relative_to(ROOT))


def clean() -> None:
    removed = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for d in [d for d in dirnames if d in CACHE_DIRS]:
            shutil.rmtree(Path(dirpath) / d, ignore_errors=True)
            dirnames.remove(d)
            removed += 1
        for f in filenames:
            if f.endswith((".pyc", ".pyo")) or f == ".coverage":
                (Path(dirpath) / f).unlink(missing_ok=True)
                removed += 1
    print(f"clean: removed {removed} cache folders/files")


def check() -> None:
    run(PY, "-m", "ruff", "check", ".")
    run(PY, "-m", "ruff", "format", "--check", ".")
    run(PY, "-m", "mypy", "packages", "apps")
    run(PY, "-m", "pytest", "-q", env=OFFLINE_ENV)
    run(PY, "-m", "ghidha_rag.build_corpus", "--check")


def evaluate() -> None:
    run(PY, "-m", "evals.runners.retrieval_eval", "--gate", "baseline")
    run(PY, "-m", "evals.runners.answer_eval", env=OFFLINE_ENV)
    run(
        PY,
        "-m",
        "evals.loop.compare",
        "--kind",
        "retrieval",
        "--current",
        latest("*retrieval-local-pipeline*.json"),
    )
    run(PY, "-m", "evals.loop.compare", "--kind", "answers", "--current", latest("*answers*.json"))
    run(PY, "-m", "evals.loop.trajectory", env=OFFLINE_ENV)


def golden() -> None:
    run(PY, "-m", "evals.runners.golden_eval", env=OFFLINE_ENV)
    run(PY, "-m", "evals.runners.golden_report", latest("*-golden.json"))
    # per question against the committed baseline: a flat average can hide lost questions
    run(PY, "-m", "evals.loop.compare", "--kind", "golden", "--current", latest("*-golden-items.json"))


def up() -> None:
    run("docker", "compose", "up", "--build")


ACTIONS = {
    "all": (clean, check),
    "clean": (clean,),
    "check": (check,),
    "eval": (evaluate,),
    "golden": (golden,),
    "up": (up,),
}


def main() -> int:
    ap = argparse.ArgumentParser(description="ghidha-v2: one command for checks, evals and the local stack")
    ap.add_argument("action", nargs="?", default="all", choices=ACTIONS, help="default: clean + check")
    action = ap.parse_args().action
    try:
        for step in ACTIONS[action]:
            step()
    except StepFailed as e:
        print(f"\n{action}: FAILED (exit {e.code})", file=sys.stderr)
        return e.code
    print(f"\n{action}: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
