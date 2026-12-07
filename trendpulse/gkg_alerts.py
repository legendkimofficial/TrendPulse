"""AlertSource for the live GKG snapshot, without replaying or loading raw articles.

The page polls the alert API. Each new published snapshot is evaluated once; this is
in-process monitoring, not a persistent delivery service. Counts cover only the keys
retained in snapshot.json and at most its seven-day hourly history.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .features.alerts.core import RuleError

KST = timezone(timedelta(hours=9))
DAY = 86400


class GkgAlertSource:
    top_max = 20
    reentry_gap = 1
    max_window_days = 7
    description = ("7일 주요 이슈 Top 20과 신규 이슈의 급상승 배수를 감시합니다. "
                   "화면이 열려 있는 동안 새 스냅샷을 확인하며, 시간 조건은 KST 날짜 기준입니다. "
                   "언급 수는 스냅샷에 보관된 개체의 시간별 집계(최근 최대 7일)입니다. "
                   "규칙과 알림은 서버를 재시작하면 초기화됩니다.")

    def __init__(self, reader):
        self._get_reader = reader
        self.reader = None
        self._identity = None
        self._callbacks = []
        self._names = {}
        self._rows = {}
        self._time = 0
        self.refresh()

    def subscribe(self, fn):
        self._callbacks.append(fn)

    def refresh(self):
        reader = self._get_reader()
        if reader is None or reader.t is None:
            return
        snap = reader.snap
        identity = (reader.t, snap.get("built_utc"))
        if identity == self._identity:
            return
        previous_judgment = self.reader.t if self.reader is not None else None
        initial = self._identity is None
        self.reader, self._identity = reader, identity
        self._time = reader.t
        try:
            self._time = max(reader.t, int(datetime.fromisoformat(
                snap.get("built_utc", "").replace("Z", "+00:00")).timestamp()))
        except (TypeError, ValueError):
            pass
        self._names, self._rows = {}, {}
        # Major rows first, so an ambiguous one-word alias follows its best rank.
        for tab in ("major", "new", "trend"):
            groups = snap.get("tabs", {}).get(tab, {}).get("rows", {})
            for kind in ("all", "P", "O", "L"):
                for row in groups.get(kind, []):
                    key = row["key"]
                    name = " ".join(key[2:].casefold().split())
                    if key not in self._names.get(name, []):
                        self._names.setdefault(name, []).append(key)
                    self._rows.setdefault(key, row)
        for key in snap.get("evidence", {}):
            name = " ".join(key[2:].casefold().split())
            if key not in self._names.get(name, []):
                self._names.setdefault(name, []).append(key)
        # Missing/warming-up rankings do not create artificial exit/entry events.
        if self._tab("major").get("status") == "ok":
            for fn in self._callbacks:
                fn(self.current_top(), not initial and reader.t >= previous_judgment)

    def _tab(self, name):
        return {} if self.reader is None else self.reader.snap.get("tabs", {}).get(name, {})

    def clock(self):
        return self._time, datetime.fromtimestamp(self._time, KST).date().isoformat()

    def current_top(self):
        if self._tab("major").get("status") != "ok":
            return []
        # An entity tagged as both P:/O:/L: is a single name in the alert UI.
        out, seen = [], set()
        for row in self._tab("major").get("rows", {}).get("all", []):
            name = " ".join(row["key"][2:].casefold().split())
            if name not in seen:
                out.append((name, row.get("score", 0)))
                seen.add(name)
        return out[:self.top_max]

    def _key(self, keyword):
        keyword = " ".join(keyword.casefold().split())
        keys = self._names.get(keyword)
        if keys:
            return keys[0]
        for name, keys in self._names.items():
            if keyword in name.split():
                return keys[0]
        return None

    def bursts(self):
        tab = self._tab("new")
        if tab.get("status") != "ok":
            return []
        out = []
        for row in tab.get("rows", {}).get("all", []):
            name = " ".join(row["key"][2:].casefold().split())
            out.append({"keyword": name, "lift": row.get("lift") or 0,
                        "evidence": row.get("articles_72h", row.get("evidence", 0)),
                        "excess": row.get("rate", 0)})
        return out

    def mentions(self, keyword, days):
        if self.reader is None:
            return 0
        key = self._key(keyword)
        hourly = self.reader.snap.get("hourly") or {}
        counts = hourly.get("counts", {}).get(key, [])
        start, step = hourly.get("start", 0), hourly.get("step", 3600)
        # Counts are whole UTC-hour buckets; include buckets intersecting the
        # requested rolling duration, and never invent history before the file.
        lo = self._time - min(days, self.max_window_days) * DAY
        return sum(n for i, n in enumerate(counts)
                   if start + (i + 1) * step > lo and start + i * step <= self._time)

    def evidence(self, keyword):
        if self.reader is None:
            return 0
        return self.reader.snap.get("evidence", {}).get(self._key(keyword), {}).get("total", 0)

    def related(self, keyword, limit):
        key = self._key(keyword)
        if key is None or self.reader is None:
            return []
        articles = self.reader.evidence(key, limit=limit)["articles"]
        return [{"id": a["idx"], "headline": a["title"], "link": a["url"]} for a in articles]

    def vocab(self):
        return set(self._names)

    @property
    def examples(self):
        top = self.current_top()
        name = top[0][0] if top else "donald trump"
        return [f"'{name}'가 Top 10에 처음 들어오면 알려줘",
                f"'{name}'가 최근 3일 동안 5건 이상 나오면",
                "어떤 키워드든 3배 이상 급상승하면 하루 3개까지"]

    def validate_rule(self, raw):
        if self.reader is None or self.reader.t is None:
            raise RuleError("아직 실시간 스냅샷이 없습니다. 수집 결과가 도착한 뒤 알림을 켜세요.")
        if raw.get("trigger") == "mentions" and float(raw.get("window_days") or 3) > self.max_window_days:
            raise RuleError("실시간 언급 수는 최근 7일까지만 감시할 수 있습니다.")

    def resolve(self, keyword):
        return self._key(keyword)
