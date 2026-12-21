"""LLM-judge calibration: agreement between the judge and two human reviewers.

    python -m evals.loop.judge_calibration labels.jsonl

Each line: {"id": "...", "language": "ar|en|mixed", "judge": true|false, "human_a": bool, "human_b": bool}
The judge may gate releases only while Cohen's kappa(judge, human consensus) ≥ 0.6 in every
language; below that it reports but does not block (build plan). Re-run whenever the judge
model or judge prompt changes.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

GATE = 0.6


def cohen_kappa(a: list[bool], b: list[bool]) -> float:
    n = len(a)
    if n == 0:
        return 0.0
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def calibrate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_lang: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_lang[r.get("language", "all")].append(r)
        by_lang["overall"].append(r)
    out: dict[str, Any] = {}
    for lang, rs in by_lang.items():
        agreed = [r for r in rs if r["human_a"] == r["human_b"]]  # consensus items only
        out[lang] = {
            "n": len(rs),
            "human_kappa": round(cohen_kappa([r["human_a"] for r in rs], [r["human_b"] for r in rs]), 3),
            "judge_kappa": round(
                cohen_kappa([r["judge"] for r in agreed], [r["human_a"] for r in agreed]), 3
            ),
        }
    out["judge_may_gate"] = all(v["judge_kappa"] >= GATE for k, v in out.items() if isinstance(v, dict))
    return out


def main() -> None:
    rows = [json.loads(x) for x in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if x]
    result = calibrate(rows)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["judge_may_gate"] else 2)


if __name__ == "__main__":
    main()
