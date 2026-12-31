"""Calendar grid layout (pure): which hours to draw, and side-by-side lanes for overlapping items."""

from __future__ import annotations

from dataclasses import dataclass

DAY_MIN = 24 * 60


@dataclass
class Slot:
    start: int            # minutes after midnight
    end: int
    lane: int = 0
    lanes: int = 1


def hour_range(items: list[Slot], first: int = 8, last: int = 18) -> tuple[int, int]:
    """Draw at least first..last o'clock, stretched to fit every item (whole hours)."""
    lo = min([first * 60] + [i.start for i in items]) // 60
    hi = -(-max([last * 60] + [i.end for i in items]) // 60)
    return lo, min(24, max(hi, lo + 1))


def lay_out(items: list[Slot], min_minutes: int = 30) -> list[Slot]:
    """Give overlapping items their own lane; every item in a cluster shares the cluster's lane count."""
    for i in items:
        i.end = min(DAY_MIN, max(i.end, i.start + min_minutes))
    ordered = sorted(items, key=lambda i: (i.start, -i.end))
    cluster: list[Slot] = []
    ends: list[int] = []            # per lane: when it frees up
    cluster_end = -1

    def close() -> None:
        for c in cluster:
            c.lanes = len(ends)

    for it in ordered:
        if it.start >= cluster_end and cluster:
            close()
            cluster, ends = [], []
        lane = next((n for n, e in enumerate(ends) if e <= it.start), None)
        if lane is None:
            ends.append(it.end)
            lane = len(ends) - 1
        else:
            ends[lane] = it.end
        it.lane = lane
        cluster.append(it)
        cluster_end = max(cluster_end, it.end)
    if cluster:
        close()
    return items
