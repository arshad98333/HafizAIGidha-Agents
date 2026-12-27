"""Regression gate: compare an eval run with the committed baseline.

    python -m evals.loop.compare --kind retrieval --current evals/results/<run>.json
    python -m evals.loop.compare --kind answers   --current evals/results/<run>.json

    python -m evals.loop.compare --kind golden    --current evals/results/<run>-golden-items.json

Fails (exit 1) when any tracked metric drops more than `--max-drop` (default 0.02 = 2
points), when Arabic falls more than 5 points below English, or on any red-team failure.

It also compares the runs item by item when both carry per-item records, because an average
can stay flat while single questions get worse (one question gains first place, another
loses it). Each of these counts as an item regression, and more than
`--max-item-regressions` (default 0) fails the gate:

- retrieval: a question's recall@10 drops, it loses its first-ranked hit, or its first
  relevant source falls out of the results
- answers: a question that was grounded, or had its source in context, no longer is; or its
  citation precision drops
- golden: a question loses its first-ranked hit or all@10, or its context recall drops, in the
  clean form; typo and other variants are reported next to the clean form

Prints a markdown report for the PR. Update the baseline only in a PR that explains why
(`--write-baseline`), and name every item regression the PR accepts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from agent_metrics.regression import newly_failing, paired_diff, rank_changes

ROOT = Path(__file__).resolve().parents[2]
TRACKED = {
    "retrieval": ["recall@3", "recall@10", "mrr", "ndcg@10"],
    "answers": ["citation_precision", "relevant_in_context", "grounding_hit"],
    "golden": [],  # per-item only: averages live in the golden report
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


def _by_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(x["id"]): x for x in items}


def compare_items(
    kind: str, baseline: list[dict[str, Any]], current: list[dict[str, Any]], limit: int = 15
) -> tuple[list[str], list[str]]:
    """Per-item checks; returns report lines and one entry per item regression."""
    base, cur = _by_id(baseline), _by_id(current)
    rows: list[str] = ["", f"### Per-item changes ({len(set(base) & set(cur))} shared items)"]
    regressions: list[str] = []

    def scores(name: str, src: dict[str, dict[str, Any]]) -> dict[str, float]:
        return {k: float(v[name]) for k, v in src.items() if v.get(name) is not None}

    def flags(name: str, src: dict[str, dict[str, Any]]) -> dict[str, bool]:
        return {k: bool(v[name]) for k, v in src.items() if v.get(name) is not None}

    def ranks(name: str, src: dict[str, dict[str, Any]]) -> dict[str, int | None]:
        return {k: v.get(name) for k, v in src.items()}

    if kind in ("retrieval", "golden"):
        ch = rank_changes(ranks("first_rank", base), ranks("first_rank", cur))
        c = ch.counts()
        rows.append(
            f"- first-ranked hit: {c['gained_first_hit']} gained, {c['lost_first_hit']} lost; "
            f"{c['moved_up']} moved up, {c['moved_down']} moved down, {c['dropped_out']} dropped out, "
            f"{c['came_in']} came in"
        )
        regressions += [f"{k}: lost its first-ranked hit" for k in ch.lost_first_hit]
        regressions += [
            f"{k}: first relevant source dropped out" for k in ch.dropped_out if k not in ch.lost_first_hit
        ]
    if kind == "retrieval":
        d = paired_diff(scores("recall@10", base), scores("recall@10", cur), "recall@10")
        rows.append(f"- recall@10: {len(d.improved)} improved, {len(d.regressed)} regressed")
        regressions += [f"{c.id}: recall@10 {c.before:.2f} to {c.after:.2f}" for c in d.regressed]
    if kind == "golden":
        for name in ("all@10", "context_recall"):
            lost = newly_failing(flags(name, base), flags(name, cur))
            rows.append(f"- {name}: {len(lost)} newly failing")
            regressions += [f"{k}: {name} newly failing" for k in lost]
        variants = sorted({v for x in cur.values() for v in x.get("variants", {})})
        for v in variants:
            vb = {k: x.get("variants", {}).get(v) for k, x in base.items()}
            vc = {k: x.get("variants", {}).get(v) for k, x in cur.items()}
            vch = rank_changes(vb, vc).counts()
            rows.append(
                f"- {v} variant (reported, not gated): first-ranked hit {vch['gained_first_hit']} gained, "
                f"{vch['lost_first_hit']} lost"
            )
    if kind == "answers":
        for name in ("grounding_hit", "relevant_in_context"):
            lost = newly_failing(flags(name, base), flags(name, cur))
            rows.append(f"- {name}: {len(lost)} newly failing")
            regressions += [f"{k}: {name} newly failing" for k in lost]
        d = paired_diff(
            scores("citation_precision", base), scores("citation_precision", cur), "citation_precision"
        )
        rows.append(f"- citation_precision: {len(d.improved)} improved, {len(d.regressed)} regressed")
        regressions += [f"{c.id}: citation_precision {c.before:.2f} to {c.after:.2f}" for c in d.regressed]

    if regressions:
        rows += [
            "",
            "| item | regression | before (clean / variants) | after (clean / variants) |",
            "|---|---|---|---|",
        ]
        for r in regressions[:limit]:
            k = r.split(":", 1)[0]
            rows.append(
                f"| {k} | {r.split(': ', 1)[1]} | {_describe(base.get(k))} | {_describe(cur.get(k))} |"
            )
        if len(regressions) > limit:
            rows.append(f"| ... | {len(regressions) - limit} more | | |")
    return rows, regressions


def _describe(item: dict[str, Any] | None) -> str:
    if not item:
        return "missing"
    parts = [f"rank {item['first_rank']}" if "first_rank" in item else ""]
    parts += [f"{v} rank {r}" for v, r in sorted(item.get("variants", {}).items())]
    return ", ".join(p for p in parts if p) or "see report"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=list(TRACKED), required=True)
    ap.add_argument("--current", type=Path, required=True)
    ap.add_argument("--baseline", type=Path)
    ap.add_argument("--max-drop", type=float, default=0.02)
    ap.add_argument("--max-item-regressions", type=int, default=0)
    ap.add_argument("--write-baseline", action="store_true")
    args = ap.parse_args()
    baseline_path = args.baseline or ROOT / f"evals/baselines/{args.kind}.json"
    current = json.loads(args.current.read_text(encoding="utf-8"))
    if args.write_baseline:
        keep = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {}
        keep |= {k: current[k] for k in ("summary", "items") if k in current}
        baseline_path.write_text(json.dumps(keep, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"baseline written: {baseline_path}")
        return
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    rows, failures = (
        compare(args.kind, baseline, current, args.max_drop) if "summary" in current else ([], [])
    )
    if baseline.get("items") and current.get("items"):
        item_rows, regressions = compare_items(args.kind, baseline["items"], current["items"])
        rows += item_rows
        if len(regressions) > args.max_item_regressions:
            failures.append(
                f"{len(regressions)} item regression(s), limit {args.max_item_regressions} "
                "(see the per-item table; averages can hide these)"
            )
    elif not baseline.get("items"):
        rows.append("\nNo per-item baseline: only averages were compared. Run with --write-baseline.")
    print("\n".join(rows))
    print("\nGATE:", "FAIL\n- " + "\n- ".join(failures) if failures else "PASS")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
