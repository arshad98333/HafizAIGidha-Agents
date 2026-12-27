# ADR 0013 · Regression gates compare runs item by item, not only by averages

Status: accepted · 2026-12-27

**Context.** Every eval gate compared averages: slice means against a baseline (`compare.py`),
fixed floors (`retrieval_eval --gate`), absolute thresholds (`agent_metrics_eval`), and net
deltas for typo robustness. An average can stay flat while single items get worse. The
counterexample, raised on issue #7: a typo fix moves the right source to first place for the
typo question and to second place for the clean one. Hit@1 stays at 50% and MRR at 0.75, yet a
clean question lost its first hit. With 1,000 questions, dozens of such swaps net to zero. The
agent gates have the same gap: Ask end state passes at 0.85, so a task that used to pass can
start failing without moving the gate.

**Decision.** Runs are joined on item id and compared item by item.

- `agent_metrics.regression` (standard library, reusable): `paired_diff` (improved and
  regressed items, worst first, and `masked` when the mean did not drop), `rank_changes`
  (lost and gained first-ranked hits, moved, dropped out), `newly_failing`, `task_outcomes`.
- Every runner writes per-item records: `retrieval_eval` and `answer_eval` add `items` to
  their result, `golden_eval` writes `<run>-golden-items.json` with each question's rank,
  all@10, context recall and the rank of its typo and other variants. The committed baselines
  carry these records.
- `evals.loop.compare` fails when the item regressions exceed `--max-item-regressions`
  (default 0): a lost first-ranked hit, a source that dropped out, a recall@10 or citation
  precision drop, or a question that is no longer grounded. Variants are reported beside
  the clean question but gated only in its clean form.
- `agent_metrics_eval` records per-task outcomes and adds the gate "previously passing tasks now
  failing" against the newest committed evidence.
- The golden report shows, per comparison, how many questions got better and worse and how many
  gained or lost their first hit, and for each perturbation the flips behind the net delta.

**Consequences.** A change that trades one question for another fails CI until the PR either
fixes it or accepts it: rerun with `--write-baseline` and name the accepted regressions in the
PR. That is the intended review moment. Gates remain deterministic because the offline
pipeline is deterministic; a live-model eval would need a tolerance, which `--max-item-regressions`
provides. The paired bootstrap still answers whether a mean change is real; the item checks
answer which questions moved.
