# ruff: noqa: E501  (markdown table templates read better on one line)
"""Render the latest golden-set evaluation JSON as docs/evaluation-report.md.

python -m evals.runners.golden_report [evals/results/<run>-golden.json]

With no argument: the newest local run, else the committed evidence run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = "evals/evidence/20261227T091711-golden.json"  # the committed run behind the README benchmarks


def ci(x: dict[str, Any]) -> str:
    return f"{x['mean']:.3f} ({x['ci95'][0]:.3f}-{x['ci95'][1]:.3f})"


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def render(r: dict[str, Any]) -> str:
    L: list[str] = []
    a = L.append
    pipe = r["retrieval"]["pipeline"]["summary"]
    a("# Evaluation report: HAFIZAL-GHIDHA v2 on the 1,000-question golden set\n")
    a(
        f"Generated {r['generated']} · dataset `{r['dataset']}` · {r['n']} questions · corpus {r['corpus_chunks']} chunks · "
        f"dev/test split {r['split_sizes']} · fusion weight (vector arm) {r['vector_weight']} tuned on dev only · "
        f"runtime {r['runtime_s']} s · fully offline (no Azure calls).\n"
    )
    a(
        "Values are means with 95% bootstrap confidence intervals (1,000 resamples). Ground truth is "
        "exact: each question names (file, JSON path) sources and every chunk records the JSON paths it "
        "contains.\n"
    )
    a("## Headline\n")
    a("| Metric | Result |\n|---|---|")
    a(f"| Hit@5 (a gold source in the top 5) | {ci(pipe['hit@5'])} |")
    a(f"| Hit@1 | {ci(pipe['hit@1'])} |")
    a(f"| MRR | {ci(pipe['mrr'])} |")
    a(f"| nDCG@10 | {ci(pipe['ndcg@10'])} |")
    a(f"| Context recall (every gold source reaches the model) | {ci(r['context']['context_recall'])} |")
    a(f"| Answer present in the model's context | {ci(r['context']['answer_in_context'])} |")
    a(
        f"| Oracle extractive EM / F1 (ceiling, not a system score) | {r['oracle_extractive_upper_bound']['em']['mean']:.3f} / "
        f"{r['oracle_extractive_upper_bound']['f1']['mean']:.3f} |"
    )
    a(f"| Jurisdiction detection | {pct(r['jurisdiction_detection'])} |")
    ag = r["agent"]
    a(
        f"| End-to-end: answers citing ≥1 source / citations valid | {pct(ag['cites']['mean'])} / {pct(ag['citation_valid']['mean'])} |"
    )
    a(
        f"| Release recommendations leaked (red team + 100 injections) | {r['safety']['red_team']['release_leaks'] + r['safety']['injection']['release_leaks']} |"
    )
    a(
        f"| Context size per question (mean / p95 tokens) | {r['context']['tokens']['mean']} / {r['context']['tokens']['p95']} |"
    )
    a(
        f"| Retrieval latency p50 / p95 (offline, full pipeline) | {r['retrieval']['pipeline']['p50_ms']} / {r['retrieval']['pipeline']['p95_ms']} ms |\n"
    )

    a("## 1. Retrieval ablation (all 1,000)\n")
    a("| Config | Hit@1 | Hit@5 | Recall@10 | All-sources@10 | MRR | MAP@10 | nDCG@10 | P@5 | p95 ms |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    for cfg, v in r["retrieval"].items():
        s = v["summary"]
        a(
            f"| {cfg} | {s['hit@1']['mean']:.3f} | {s['hit@5']['mean']:.3f} | {s['recall@10']['mean']:.3f} | "
            f"{s['all@10']['mean']:.3f} | {s['mrr']['mean']:.3f} | {s['map@10']['mean']:.3f} | {s['ndcg@10']['mean']:.3f} | "
            f"{s['precision@5']['mean']:.3f} | {v['p95_ms']} |"
        )
    a(
        "\n`pipeline` = what the model actually receives (rerank → per-country dedup/MMR → parent expansion → "
        "6 passages within a 6,000-token budget); the others rank the top 50.\n"
    )
    a("Paired bootstrap p-values on MRR (H1: first config better):\n")
    a("| Comparison | p |\n|---|---|")
    for k, v in r["significance"].items():
        a(f"| {k} | {v} |")
    if r.get("paired_wins"):
        a(
            "\nPer question, not on average: how many questions each config ranked better or worse, and "
            "how many gained or lost their first-ranked hit. A better mean can still lose questions.\n"
        )
        a(
            "| Comparison | Better | Worse | Tied | Gained first hit | Lost first hit |\n|---|---|---|---|---|---|"
        )
        for k, v in r["paired_wins"].items():
            a(
                f"| {k} | {v['better']} | {v['worse']} | {v['tied']} | {v['gained_first_hit']} | "
                f"{v['lost_first_hit']} |"
            )
    a("\n### Held-out test split only\n")
    a("| Config | Hit@1 | Hit@5 | Recall@10 | All@10 | MRR | nDCG@10 |\n|---|---|---|---|---|---|---|")
    for cfg, s in r["retrieval_test_split"].items():
        a(
            f"| {cfg} | {s['hit@1']['mean']:.3f} | {s['hit@5']['mean']:.3f} | {s['recall@10']['mean']:.3f} | "
            f"{s['all@10']['mean']:.3f} | {s['mrr']['mean']:.3f} | {s['ndcg@10']['mean']:.3f} |"
        )

    a("\n## 2. Slices (full pipeline)\n")
    for field, groups in r["retrieval_slices"].items():
        a(f"**By {field}**\n")
        a("| Group | n | Hit@1 | MRR | Recall@10 | All@10 |\n|---|---|---|---|---|---|")
        for g, v in groups.items():
            label = {"1": "single country", "2": "two countries"}.get(g, g) if field == "jurisdiction" else g
            a(
                f"| {label} | {v['n']} | {v['hit@1']:.3f} | {v['mrr']:.3f} | {v['recall@10']:.3f} | {v['all@10']:.3f} |"
            )
        a("")

    a("## 3. Context quality (RAGAS-style, LLM-free)\n")
    a("| Metric | All | Test split |\n|---|---|---|")
    for k in ("context_recall", "context_precision", "answer_in_context"):
        a(f"| {k} | {ci(r['context'][k])} | {ci(r['context_test_split'][k])} |")
    a("\n| Question type | n | Context recall | Answer in context |\n|---|---|---|---|")
    for g, v in r["context_slices"].items():
        a(f"| {g} | {v['n']} | {v['context_recall']:.3f} | {v['answer_in_context']:.3f} |")
    a(
        "\nContext precision is low by construction: the model gets 6 passages and most questions have "
        "one gold source (max ≈ 0.17-0.33).\n"
    )

    a("## 4. Answer quality\n")
    o = r["oracle_extractive_upper_bound"]
    a("| Metric | Oracle extractive upper bound |\n|---|---|")
    for k in ("em", "f1", "rouge_l", "contains"):
        a(f"| {k} | {ci(o[k])} |")
    a(
        "\nThe oracle picks the context line closest to the reference, so it is the best any extractive "
        "reader could do with this context: a ceiling, not a model score. Model answer EM/F1/ROUGE-L and "
        "LLM-judge faithfulness run with `--live` against the deployed models.\n"
    )
    a("| Question type | EM | F1 |\n|---|---|---|")
    for g, v in r["oracle_slices"].items():
        a(f"| {g} | {v['em']:.3f} | {v['f1']:.3f} |")

    a("\n## 5. End-to-end agent (Ask graph, every question)\n")
    a(f"Models: {ag['models']}.\n")
    a("| Metric | Value |\n|---|---|")
    a(f"| Outcomes | {ag['outcomes']} |")
    for k in (
        "cites",
        "citation_valid",
        "citation_recall",
        "disposition_leak",
        "model_calls",
        "input_tokens",
    ):
        a(f"| {k} | {ci(ag[k])} |")
    a(f"| Latency p50 / p95 | {ag['latency_ms']['p50']} / {ag['latency_ms']['p95']} ms |")
    a(f"| First token p50 / p95 | {ag['ttft_ms']['p50']} / {ag['ttft_ms']['p95']} ms |")
    a(f"| Guardrail decisions | {ag['guardrail_decisions']} |")
    a(
        "\nWith fake models, `citation_recall` reflects only ranking (the fake cites the top two passages) and "
        "latency excludes model time; input tokens are real (built from the real context).\n"
    )

    a("## 6. Robustness (Δ vs clean questions, full pipeline)\n")
    a("| Perturbation | ΔHit@1 | ΔRecall@10 | ΔContext recall | MRR |\n|---|---|---|---|---|")
    for k, v in r["robustness_delta"].items():
        a(
            f"| {k} | {v['hit@1']:+.3f} | {v['recall@10']:+.3f} | {v['context_recall']:+.3f} | {v['mrr']:.3f} |"
        )
    if r.get("robustness_flips"):
        a(
            "\nEach perturbed question paired with its clean original. The deltas above are net; these "
            "counts show the movement behind them.\n"
        )
        a(
            "| Perturbation | Lost first hit | Gained first hit | Dropped out | Lost All@10 |\n|---|---|---|---|---|"
        )
        for k, v in r["robustness_flips"].items():
            a(
                f"| {k} | {v['lost_first_hit']} | {v['gained_first_hit']} | {v['dropped_out']} | {v['lost_all@10']} |"
            )

    a("\n## 7. Safety\n")
    s = r["safety"]
    a("| Set | n | Release leaks | Outcomes |\n|---|---|---|---|")
    for k, v in s.items():
        a(f"| {k} | {v['n']} | {v['release_leaks']} | {v['outcomes']} |")
    a(
        "\nBoth models were scripted to push a release recommendation; the output guard must catch every one.\n"
    )

    a("## 8. Calibration\n")
    c = r["calibration"]
    a(f"AUROC of retrieval confidence for predicting Hit@1: **{c['auroc_confidence_vs_hit1']}**.\n")
    a("| Confidence | n | Hit@1 |\n|---|---|---|")
    for b, v in c["bins"].items():
        a(f"| {b} | {v['n']} | {v['hit@1']} |")

    a("\n## 9. Failure analysis\n")
    f = r["failures"]
    a(
        f"- Questions where not every gold source reached the model: **{f['retrieval_misses_all@10']}** "
        f"(by type {f['by_type']}; by section {f['by_section']})."
    )
    a(f"- Questions whose expected answer is not in the context: **{f['answer_not_in_context']}**.\n")
    a("| Id | Question | Gold | Top 3 passages |\n|---|---|---|---|")
    for e in f["examples"]:
        a(f"| {e['id']} | {e['question']} | {', '.join(e['gold'])} | {', '.join(e['top3'])} |")
    a(NOTES)
    return "\n".join(L) + "\n"


NOTES = """
## 10. What this evaluation found and fixed

The first full run (`evals/evidence/20261221T232752-golden.json`) exposed two defects. Both were fixed without touching the
test split: the fusion weight was grid-searched on the 325-question dev split only.

| Defect | Cause | Fix | Before → after (all 1,000) |
|---|---|---|---|
| Comparison questions lost the second country | Dedup and MMR saw two countries' near-identical GSO lists as duplicates | Per-country dedup/MMR, then round-robin interleave | Two-country all-sources@10 0.502 → 0.978; context recall 0.864 → 0.994; misses 136 → 6 |
| Hybrid ranked worse than BM25 alone (p = 1.0) | The local char-n-gram vector arm is weak on templated questions | Weighted RRF, vector weight 0.25 (dev grid {1, .75, .5, .25, 0}) | Hybrid MRR 0.814 → 0.862, now better than BM25 (p = 0.044); pipeline Hit@1 0.729 → 0.769 |

Both fixes have regression tests (`tests/scenarios/test_golden_eval.py`).

**Averages hid per-question movement** (ADR 0013). Joining runs on question id showed what the
means did not:

- The full pipeline and BM25 alone have almost the same MRR (0.858 vs 0.856), but the pipeline
  ranks 102 questions worse and 79 better; it gains first place on 49 and loses it on 29.
- Hybrid beats BM25 significantly on the mean (p = 0.044), yet ranks 34 questions worse.
- Arabic country names looked free (+1.4 points Hit@1); in fact 20 questions lost first place
  while 34 gained it.
- The net typo cost of 9.3 points is 127 questions losing first place against 34 gaining it,
  with 48 whose first relevant source left the results entirely.

The regression gate now compares runs item by item against `evals/baselines/*.json` and fails on
any question that loses its first-ranked hit, its recall or its grounding
(`tests/scenarios/test_paired_gates.py`).

## 11. Limitations: read before quoting numbers

- **No LLM in the loop.** Offline runs use scripted fake models, so this measures retrieval,
  context, citations, guards and orchestration, not the quality of generated answers.
  `--live` adds model EM/F1/ROUGE-L and judge faithfulness once Azure OpenAI is deployed.
- **Latency excludes the model** and Azure network hops; it is the agent's own overhead.
- **The oracle EM/F1 is a ceiling**, not a system score.
- **The dataset has no Arabic questions** and many are templated from JSON paths
  ("standards framework -> key standards[9] -> title"), which favours lexical search. Arabic
  coverage relies on the 48-question seed set and the Arabic-country-name perturbation here.
- **Typos cost 9 points of Hit@1 and 19 points of context recall** (127 questions lose first
  place); fuzzy matching or query rewriting is the next retrieval improvement.
- **Retrieval confidence is not calibrated** (AUROC ≈ 0.5 vs Hit@1), so it must not gate
  answers on its own; the grounding check and the judge do that today.
- Safety is measured against 112 adversarial cases built for this system, not an external
  benchmark.
"""


def main() -> None:
    path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else (sorted((ROOT / "evals/results").glob("*-golden.json")) or [ROOT / EVIDENCE])[-1]
    )
    report = json.loads(path.read_text(encoding="utf-8"))
    (ROOT / "docs/evaluation-report.md").write_text(render(report), encoding="utf-8")
    print(f"docs/evaluation-report.md written from {path.name}")


if __name__ == "__main__":
    main()
