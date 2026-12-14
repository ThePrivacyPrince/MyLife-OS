"""Never miss twice (pure). Streaks that reset to zero feed the 'start over on Monday' cycle. Here a single miss is a
warning, not a reset; only two misses in a row count as broken. Recovery days and open periods are skipped."""

from __future__ import annotations

from dataclasses import dataclass

STATE_TEXT = {"on track": "🟢 on track", "one miss": "⚠️ one miss - get back on it today",
              "missed twice": "❌ missed twice - restart today, no day one", "no data": "⚪ nothing yet"}


@dataclass(frozen=True)
class Rhythm:
    kept: int          # periods kept
    counted: int       # periods with a result (skips and open periods excluded)
    miss_run: int      # misses in a row at the end
    state: str         # on track | one miss | missed twice | no data

    @property
    def label(self) -> str:
        return STATE_TEXT[self.state]

    @property
    def score(self) -> str:
        return f"{self.kept} of {self.counted}" if self.counted else "-"


def never_twice(results: list[bool | None]) -> Rhythm:
    """results: oldest -> newest. True kept · False missed · None skipped (recovery) or still open."""
    graded = [r for r in results if r is not None]
    run = 0
    for r in reversed(graded):
        if r:
            break
        run += 1
    state = "no data" if not graded else "on track" if run == 0 else "one miss" if run == 1 else "missed twice"
    return Rhythm(sum(graded), len(graded), run, state)
