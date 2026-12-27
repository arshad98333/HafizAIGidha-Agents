"""Paired, per-item regression checks: compare two runs item by item, not by their averages.

An average can stay flat while individual items get worse. Example: a typo fix moves the
right source to first place for the typo question and to second place for the clean one.
Hit@1 and MRR are unchanged, yet one question lost its first hit. Every check here joins the
two runs on an item id and reports which items moved, so that trade-off is visible in review.

    diff = paired_diff(before_mrr, after_mrr, metric="mrr")
    diff.regressed           # items whose score dropped, worst first
    ranks = rank_changes(before_rank, after_rank)
    ranks.lost_first_hit     # items that were ranked first and no longer are
    newly_failing(before_pass, after_pass)

Items present in only one run are listed (`only_before`, `only_after`) and never counted as
a change. Standard library only, like the rest of the package.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .models import Run


@dataclass(frozen=True)
class ItemChange:
    id: str
    before: float | None
    after: float | None

    @property
    def delta(self) -> float:
        return (self.after or 0.0) - (self.before or 0.0)


@dataclass
class PairedDiff:
    """Per-item changes of one score between two runs, joined on item id."""

    metric: str
    improved: list[ItemChange] = field(default_factory=list)
    regressed: list[ItemChange] = field(default_factory=list)
    unchanged: int = 0
    only_before: list[str] = field(default_factory=list)
    only_after: list[str] = field(default_factory=list)
    mean_before: float = 0.0
    mean_after: float = 0.0

    @property
    def n(self) -> int:
        return len(self.improved) + len(self.regressed) + self.unchanged

    @property
    def masked(self) -> bool:
        """True when some items got worse while the mean did not drop: the case averages hide."""
        return bool(self.regressed) and self.mean_after >= self.mean_before - 1e-12

    def as_dict(self, limit: int = 20) -> dict[str, object]:
        return {
            "metric": self.metric,
            "n": self.n,
            "improved": len(self.improved),
            "regressed": len(self.regressed),
            "unchanged": self.unchanged,
            "mean_before": round(self.mean_before, 4),
            "mean_after": round(self.mean_after, 4),
            "masked_by_mean": self.masked,
            "worst": [
                {"id": c.id, "before": c.before, "after": c.after, "delta": round(c.delta, 4)}
                for c in self.regressed[:limit]
            ],
            "only_before": self.only_before[:limit],
            "only_after": self.only_after[:limit],
        }


def paired_diff(
    before: Mapping[str, float], after: Mapping[str, float], metric: str = "score", tol: float = 1e-9
) -> PairedDiff:
    """Join two runs on item id; an item regressed if its score fell by more than `tol`."""
    shared = [k for k in before if k in after]
    out = PairedDiff(
        metric=metric,
        only_before=sorted(k for k in before if k not in after),
        only_after=sorted(k for k in after if k not in before),
    )
    for k in shared:
        b, a = float(before[k]), float(after[k])
        if a < b - tol:
            out.regressed.append(ItemChange(k, b, a))
        elif a > b + tol:
            out.improved.append(ItemChange(k, b, a))
        else:
            out.unchanged += 1
    out.regressed.sort(key=lambda c: (c.delta, c.id))
    out.improved.sort(key=lambda c: (-c.delta, c.id))
    if shared:
        out.mean_before = sum(float(before[k]) for k in shared) / len(shared)
        out.mean_after = sum(float(after[k]) for k in shared) / len(shared)
    return out


@dataclass
class RankChanges:
    """How the rank of the first relevant result moved per item (1 = top; None = not retrieved)."""

    lost_first_hit: list[str] = field(default_factory=list)
    gained_first_hit: list[str] = field(default_factory=list)
    moved_down: list[str] = field(default_factory=list)
    moved_up: list[str] = field(default_factory=list)
    dropped_out: list[str] = field(default_factory=list)
    came_in: list[str] = field(default_factory=list)
    unchanged: int = 0

    def as_dict(self, limit: int = 20) -> dict[str, object]:
        return {
            name: {"n": len(v), "ids": v[:limit]} if isinstance(v, list) else v
            for name, v in vars(self).items()
        }

    def counts(self) -> dict[str, int]:
        return {name: len(v) if isinstance(v, list) else v for name, v in vars(self).items()}


def rank_changes(before: Mapping[str, int | None], after: Mapping[str, int | None]) -> RankChanges:
    """Compare the 1-based rank of the first relevant result per item, joined on id."""
    out = RankChanges()
    for k in sorted(k for k in before if k in after):
        b, a = before[k], after[k]
        if b == a:
            out.unchanged += 1
            continue
        if b == 1:
            out.lost_first_hit.append(k)
        if a == 1:
            out.gained_first_hit.append(k)
        if b is not None and a is None:
            out.dropped_out.append(k)
        elif b is None and a is not None:
            out.came_in.append(k)
        elif b is not None and a is not None:
            (out.moved_down if a > b else out.moved_up).append(k)
    return out


def first_rank(mrr: float) -> int | None:
    """Rank of the first relevant result from its reciprocal rank (0 = not retrieved)."""
    return round(1 / mrr) if mrr > 0 else None


def newly_failing(before: Mapping[str, bool], after: Mapping[str, bool]) -> list[str]:
    """Items that passed before and fail now (shared ids only)."""
    return sorted(k for k, ok in before.items() if ok and k in after and not after[k])


def newly_passing(before: Mapping[str, bool], after: Mapping[str, bool]) -> list[str]:
    return sorted(k for k, ok in before.items() if not ok and k in after and after[k])


def task_outcomes(runs: Iterable[Run]) -> dict[str, bool]:
    """Per task: True only if every verified trial succeeded (the pass^k view of one task)."""
    by_task: dict[str, list[bool]] = defaultdict(list)
    for r in runs:
        if r.success is not None:
            by_task[r.task_id].append(r.success)
    return {t: all(v) for t, v in sorted(by_task.items()) if v}


def to_markdown(diff: PairedDiff, limit: int = 10) -> str:
    lines = [
        f"**{diff.metric}**: {len(diff.improved)} improved, {len(diff.regressed)} regressed, "
        f"{diff.unchanged} unchanged (mean {diff.mean_before:.3f} to {diff.mean_after:.3f})"
    ]
    if diff.masked:
        lines.append("Warning: the mean did not drop, but some items did. Review them before merging.")
    if diff.regressed:
        lines += ["", "| item | before | after | delta |", "|---|---|---|---|"]
        lines += [
            f"| {c.id} | {c.before:.3f} | {c.after:.3f} | {c.delta:+.3f} |" for c in diff.regressed[:limit]
        ]
    return "\n".join(lines)
