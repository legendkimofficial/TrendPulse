"""What the alert module needs from a stream engine, and the adapter for the HuffPost engine.

To put alerts on another engine (GDELT GAL / GKG, ...), write a class with the members of
``AlertSource`` and pass it to ``install()``. Nothing in ``core.py`` touches an engine directly.
"""
from __future__ import annotations

from bisect import bisect_left
from typing import Callable, Protocol

SnapshotFn = Callable[[list, bool], None]


class AlertSource(Protocol):
    top_max: int        # largest Top N a rule may watch (the dashboard's K)
    reentry_gap: int    # snapshots a keyword must stay outside before a re-entry alerts again

    def subscribe(self, fn: SnapshotFn) -> None:
        """Call ``fn(top, live)`` after every ranking snapshot. ``top`` = [(keyword, score)],
        best first; ``live`` = False for the snapshot of a stream (re)start, True while playing."""

    def clock(self) -> tuple[int, str]:
        """(position, "YYYY-MM-DD") of the stream now. The position is stored, never interpreted."""

    def current_top(self) -> list[tuple[str, float]]:
        """The latest snapshot's ranking (used when a rule is armed between snapshots)."""

    def bursts(self) -> list[dict]:
        """Rows with "keyword", "lift" (short / expected), "evidence" (recent headlines), "excess"."""

    def mentions(self, keyword: str, days: int) -> int:
        """Headlines with ``keyword`` in the last ``days`` stream days, today included."""

    def evidence(self, keyword: str) -> int:
        """Headlines with ``keyword`` in the ranking's recent window (the 근거 column)."""

    def related(self, keyword: str, limit: int) -> list[dict]:
        """Newest headlines with ``keyword`` up to now: dicts with "id", "headline", "link"."""

    def vocab(self) -> set[str] | None:
        """Every keyword the stream can produce, to reject typos when a rule is added; None skips it."""

    # Optional, enables the preview ("would have fired N times in the last 30 days"):
    # def replay(self, days: int) -> tuple[AlertSource, Callable[[], None], str, str]:
    #     """A source over a COPY of the stream rewound ``days`` days, a function that plays the
    #     copy up to the live position, and the (start, end) dates."""


class TrendEngineSource:
    """``AlertSource`` for ``trendpulse.engine.TrendEngine`` (the HuffPost replay)."""

    def __init__(self, engine):
        self.engine = engine
        self._vocab: set[str] | None = None

    @property
    def top_max(self) -> int:
        return self.engine.config.k

    @property
    def reentry_gap(self) -> int:
        return self.engine.config.new_entry_gap

    def subscribe(self, fn: SnapshotFn) -> None:
        self.engine.snapshot_listeners.append(fn)

    def clock(self) -> tuple[int, str]:
        e = self.engine
        return e.now, e.articles[max(e.now, 0)].date

    def current_top(self) -> list[tuple[str, float]]:
        snaps = self.engine.rank_snaps
        return list(snaps[-1][2]) if snaps else []

    def bursts(self) -> list[dict]:
        return self.engine.burst(30)

    def mentions(self, keyword: str, days: int) -> int:
        e = self.engine
        if e.now < 0:
            return 0
        lo = bisect_left(e._day, e._day[e.now] - days + 1) - 1     # exclusive lower bound
        return e.mentions_between(keyword, lo, e.now)

    def evidence(self, keyword: str) -> int:
        lo, _, _, _ = self.engine._recent_windows()
        return self.engine.mentions_between(keyword, lo, self.engine.now)

    def related(self, keyword: str, limit: int) -> list[dict]:
        return self.engine.related(keyword, limit=limit, as_of=self.engine.now)

    def replay(self, days: int):
        from datetime import date, timedelta
        from ...engine import TrendEngine
        e = self.engine
        end_t = e.now
        if end_t < 0:
            raise ValueError("stream not started")
        end = e.articles[end_t].date
        start = (date.fromisoformat(end) - timedelta(days=days)).isoformat()
        copy = TrendEngine(e.articles, e.config)       # same articles and settings, separate state
        copy.reset(start_date=start)
        src = TrendEngineSource(copy)
        src._vocab = self._vocab

        def run() -> None:
            while not copy.finished and copy.now < end_t:
                copy.step(min(2000, end_t - copy.now))
        return src, run, start, end

    def vocab(self) -> set[str]:
        if self._vocab is None:                 # ~0.1 s for 200k headlines; built on first use
            v: set[str] = set()
            for a in self.engine.articles:
                v.update(a.tokens)
                v.update(a.phrases)
            self._vocab = v
        return self._vocab
