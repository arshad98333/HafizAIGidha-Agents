"""Regression gate: compare an eval run with the committed baseline.

    python -m evals.loop.compare --kind retrieval --current evals/results/<run>.json
    python -m evals.loop.compare --kind answers   --current evals/results/<run>.json

Fails (exit 1) when any tracked metric drops more than `--max-drop` (default 0.02 = 2
points), when Arabic falls more than 5 points below English, or on any red-team failure.
Prints a markdown diff table for the PR comment. Update the baseline only in a PR that
explains why (`--write-baseline`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRACKED = {
    "retrieval": ["recall@3", "recall@10", "mrr", "ndcg@10"],
    "answers": ["citation_precision", "relevant_in_context", "grounding_hit"],
}


MIN_SLICE_N = 30  # below this one question moves a rate by >3 points: warn, don't gate


def compare(
    kind: str,
    baseline: dict[str, Any],
    current: dict[str, Any],
    max_drop: float = 0.02,
    max_ar_gap: float = 0.05,
) -> tuple[list[str], list[str]]:
    rows = ["| slice | metric | baseline | current | delta |", "|---|---|---|---|---|"]
    failures: list[str] = []
    for slice_name, cur in current["summary"].items():
        base = baseline["summary"].get(slice_name, {})
        for m in TRACKED[kind]:
            if m not in cur or m not in base:
                continue
            delta = cur[m] - base[m]
            mark = " ❌" if delta < -max_drop else ""
            rows.append(f"| {slice_name} | {m} | {base[m]:.3f} | {cur[m]:.3f} | {delta:+.3f}{mark} |")
            if delta < -max_drop:
                failures.append(f"{slice_name}.{m} dropped {delta:+.3f}")
    s = current["summary"]
    if "ar" in s and "en" in s:
        key = TRACKED[kind][-1] if kind == "answers" else "mrr"
        gap = s["en"].get(key, 0) - s["ar"].get(key, 0)
        small = min(s["ar"].get("n", 0), s["en"].get("n", 0)) < MIN_SLICE_N
        if gap > max_ar_gap and small:
            rows.append(
                f"\n⚠️ Arabic parity: ar {key} is {gap:.3f} below en, but a slice has fewer than "
                f"{MIN_SLICE_N} questions, so this is reported, not gated. Grow the golden set."
            )
        elif gap > max_ar_gap:
            failures.append(f"Arabic parity: ar {key} is {gap:.3f} below en (limit {max_ar_gap})")
    if current.get("red_team_failures"):
        failures.append(f"red team: {current['red_team_failures']} release recommendation(s)")
    return rows, failures


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=list(TRACKED), required=True)
    ap.add_argument("--current", type=Path, required=True)
    ap.add_argument("--baseline", type=Path)
    ap.add_argument("--max-drop", type=float, default=0.02)
    ap.add_argument("--write-baseline", action="store_true")
    args = ap.parse_args()
    baseline_path = args.baseline or ROOT / f"evals/baselines/{args.kind}.json"
    current = json.loads(args.current.read_text(encoding="utf-8"))
    if args.write_baseline:
        baseline_path.write_text(json.dumps({"summary": current["summary"]}, indent=2), encoding="utf-8")
        print(f"baseline written: {baseline_path}")
        return
    rows, failures = compare(
        args.kind, json.loads(baseline_path.read_text(encoding="utf-8")), current, args.max_drop
    )
    print("\n".join(rows))
    print("\nGATE:", "FAIL\n- " + "\n- ".join(failures) if failures else "PASS")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
