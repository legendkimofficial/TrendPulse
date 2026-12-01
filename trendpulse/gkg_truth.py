"""Disaster judgment, ground-truth events and event pairing (rules/live_rules_v1.yaml v1.2, step 8).

Numbers come from the rules file; the formula texts are checked word for word (a changed rule
stops the run instead of being ignored).

  disaster_themes  an article is a disaster article if one of its themes starts with a prefix
                   (NATURAL_DISASTER, MANMADE_DISASTER); an event is a disaster if the share of
                   its articles (gkg_gap.event_articles) that are disaster articles >= share_min.
                   Post-hoc (2026-12-01): themes in exclude_themes (MANMADE_DISASTER_IMPLIED) do not
                   count; the rules dict carries them as "exclude_themes".
  ground_truth     USGS earthquakes M >= usgs_magnitude_min; GDACS events with alert level in
                   gdacs_alert_levels; a GDACS earthquake within dedup_hours and dedup_km of a USGS
                   event is the same event (the USGS record is kept, the GDACS id is listed in it).
                   v1.3: GDACS types in exclude_gdacs_types (DR) and events that occurred before
                   the evaluation range start are excluded (apply_exclusions, listed with a reason).
  matching         event <-> ground truth when all three hold:
                   location  share of the event's articles mentioning >= 1 place within R km
                             (R = radius_km_earthquake for earthquakes, radius_km_other otherwise)
                             of the ground-truth coordinates >= location_share_min
                   theme     disaster share >= disaster_theme_share_min
                   time      0 <= surge_time - occurrence <= surge_after_occurrence_max_hours
                   Several events: the earliest surge_time is paired (ties: lower event id), the
                   others are listed. detection delay = surge_time - occurrence; Korean delay =
                   paired event's first covered Korean article time - occurrence (None if none).

Articles are tuples (ts, url, themes, places[, domain, title]); places are slim places
([name, type, country, lat, lon]; old files without coordinates count as "no nearby place").
All times are UTC epoch seconds.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from trendpulse.gkg_match import RULES_PATH, read_rule_block

H = 3600
EARTH_KM = 6371.0088
GDACS_TYPES = {"EQ": "earthquake", "TC": "tropical_cyclone", "FL": "flood", "VO": "volcano",
               "DR": "drought", "WF": "wildfire"}

_TEXT = {
    "disaster_themes": {"event_is_disaster_if": "share of the event's articles with at least one such theme >= 0.30"},
    "ground_truth": {"dedup": "a GDACS earthquake within 1h and 100 km of a USGS event counts as one",
                     "exclude_before_eval_start": "events whose occurrence time is before eval_range.start_utc are excluded"},
    "matching": {
        "location": "share of the event's articles that mention at least one place within R km of the epicenter "
                    "(or GDACS coordinates) >= 0.30; R = 300 km (earthquake), 500 km (other)",
        "several_events": "the event with the earliest surge_time is paired (ties: lower event id); the others are listed",
        "detection_delay": "paired event surge_time - occurrence",
        "korean_delay": "paired event first covered Korean article time (korean_coverage) - occurrence; "
                        "null and none_within_7d if none",
    },
}


def load_rules(path: str = RULES_PATH) -> dict:
    blocks = {b: read_rule_block(path, b) for b in ("disaster_themes", "ground_truth", "matching")}
    for b, exp in _TEXT.items():
        for k, v in exp.items():
            if blocks[b].get(k) != v:
                raise ValueError(f"rules {b}.{k} = {blocks[b].get(k)!r}, code implements {v!r}")
    d, g, m = blocks["disaster_themes"], blocks["ground_truth"], blocks["matching"]
    prefixes = tuple(p.strip() for p in str(d["prefixes"]).strip("[]").split(",") if p.strip())
    exclude = tuple(p.strip() for p in str(d.get("exclude_themes", "")).strip("[]").split(",") if p.strip())
    return {
        "prefixes": prefixes, "exclude_themes": exclude, "share_min": float(d["share_min"]),
        "usgs_magnitude_min": float(g["usgs_magnitude_min"]),
        "gdacs_alert_levels": tuple(x.strip().lower() for x in g["gdacs_alert_levels"].split(",")),
        "dedup_hours": float(g["dedup_hours"]), "dedup_km": float(g["dedup_km"]),
        "exclude_gdacs_types": tuple(x.strip().upper() for x in str(g["exclude_gdacs_types"]).split(",") if x.strip()),
        "location_share_min": float(m["location_share_min"]),
        "radius_km_earthquake": float(m["radius_km_earthquake"]), "radius_km_other": float(m["radius_km_other"]),
        "disaster_theme_share_min": float(m["disaster_theme_share_min"]),
        "max_hours": float(m["surge_after_occurrence_max_hours"]),
    }


# --------------------------------------------------------------------------- geometry
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def place_coords(place) -> tuple[float, float] | None:
    if len(place) >= 5 and place[3] is not None and place[4] is not None:
        return float(place[3]), float(place[4])
    return None


# --------------------------------------------------------------------------- disaster
def is_disaster_article(themes, prefixes, exclude=()) -> bool:
    return any(t.startswith(prefixes) and t not in exclude for t in themes or ())


def disaster_share(articles, prefixes, exclude=()) -> float:
    return (sum(is_disaster_article(a[2], prefixes, exclude) for a in articles) / len(articles)
            if articles else 0.0)


def is_disaster_event(articles, rules: dict) -> bool:
    return disaster_share(articles, rules["prefixes"], rules.get("exclude_themes", ())) >= rules["share_min"]


def near_share(articles, lat: float, lon: float, radius_km: float) -> float:
    if not articles:
        return 0.0
    hit = 0
    for a in articles:
        for p in a[3] or ():
            c = place_coords(p)
            if c is not None and haversine_km(c[0], c[1], lat, lon) <= radius_km:
                hit += 1
                break
    return hit / len(articles)


# --------------------------------------------------------------------------- ground truth
def _epoch_iso(s: str) -> float:
    """'2026-11-01T00:00:00' (GDACS, taken as UTC) -> epoch seconds."""
    return datetime.fromisoformat(s.replace("Z", "")).replace(tzinfo=timezone.utc).timestamp()


def normalize_usgs(geojson: dict, mag_min: float) -> list[dict]:
    out = []
    for f in geojson.get("features", []):
        p, (lon, lat, *_) = f["properties"], f["geometry"]["coordinates"]
        if p.get("mag") is None or p["mag"] < mag_min:
            continue
        out.append({"id": f"usgs:{f['id']}", "source": "usgs", "type": "earthquake",
                    "time": p["time"] / 1000.0, "lat": lat, "lon": lon, "magnitude": p["mag"],
                    "title": p.get("title") or p.get("place"), "url": p.get("url")})
    return out


def normalize_gdacs(features: list[dict], alert_levels) -> list[dict]:
    out, seen = [], set()
    for f in features:
        p = f["properties"]
        if str(p.get("alertlevel", "")).lower() not in alert_levels:
            continue
        ident = f"gdacs:{p['eventtype']}:{p['eventid']}"
        if ident in seen:
            continue
        seen.add(ident)
        lon, lat = f["geometry"]["coordinates"][:2]
        out.append({"id": ident, "source": "gdacs", "type": GDACS_TYPES.get(p["eventtype"], p["eventtype"]),
                    "gdacs_type": p["eventtype"], "time": _epoch_iso(p["fromdate"]),
                    "to_time": _epoch_iso(p["todate"]) if p.get("todate") else None,
                    "lat": lat, "lon": lon, "alert_level": p["alertlevel"], "episode_id": p.get("episodeid"),
                    "title": p.get("name"), "url": (p.get("url") or {}).get("report")
                    if isinstance(p.get("url"), dict) else p.get("url")})
    return out


def dedup(usgs: list[dict], gdacs: list[dict], hours: float, km: float) -> tuple[list[dict], list[dict]]:
    """(events, merged): a GDACS earthquake within hours and km of a USGS event is dropped and
    listed in that USGS event's ``gdacs_ids``. Nearest-in-time USGS event wins."""
    usgs = [dict(u, gdacs_ids=[]) for u in usgs]
    kept, merged = [], []
    for g in gdacs:
        twin = None
        if g["type"] == "earthquake":
            close = [u for u in usgs if abs(u["time"] - g["time"]) <= hours * H
                     and haversine_km(u["lat"], u["lon"], g["lat"], g["lon"]) <= km]
            if close:
                twin = min(close, key=lambda u: (abs(u["time"] - g["time"]), u["id"]))
        if twin is None:
            kept.append(g)
        else:
            twin["gdacs_ids"].append(g["id"])
            merged.append({"gdacs": g["id"], "usgs": twin["id"]})
    events = sorted(usgs + kept, key=lambda e: (e["time"], e["id"]))
    return events, merged


def apply_exclusions(events: list[dict], eval_start: float, rules: dict) -> tuple[list[dict], list[dict]]:
    """(kept, excluded) by rules v1.3. ``eval_start``: epoch seconds of eval_range.start_utc."""
    kept, excluded = [], []
    for e in events:
        if e.get("source") == "gdacs" and e.get("gdacs_type") in rules["exclude_gdacs_types"]:
            excluded.append({"id": e["id"], "reason": f"gdacs type {e['gdacs_type']} excluded"})
        elif e["time"] < eval_start:
            excluded.append({"id": e["id"], "reason": "occurred before the evaluation range start"})
        else:
            kept.append(e)
    return kept, excluded


# --------------------------------------------------------------------------- pairing
def radius_for(gt: dict, rules: dict) -> float:
    return rules["radius_km_earthquake"] if gt["type"] == "earthquake" else rules["radius_km_other"]


def check_pair(gt: dict, event: dict, articles, rules: dict) -> dict:
    lag = event["surge_time"] - gt["time"]
    loc = near_share(articles, gt["lat"], gt["lon"], radius_for(gt, rules))
    dis = disaster_share(articles, rules["prefixes"], rules.get("exclude_themes", ()))
    return {"time_ok": 0 <= lag <= rules["max_hours"] * H, "location_share": loc,
            "location_ok": loc >= rules["location_share_min"], "disaster_share": dis,
            "disaster_ok": dis >= rules["disaster_theme_share_min"]}


def iso(t) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def match_ground_truth(truth: list[dict], events: list[dict], event_arts: dict, rules: dict) -> list[dict]:
    """events: gkg_gap.compute_gaps rows (event_id, keys, surge_time, first_covered_time, class);
    event_arts: {event_id: articles of the event (gkg_gap.event_articles)}. One row per truth event."""
    rows = []
    for gt in truth:
        ok = [e for e in events if all(v for k, v in check_pair(gt, e, event_arts.get(e["event_id"], ()), rules).items()
                                       if k.endswith("_ok"))]
        ok.sort(key=lambda e: (e["surge_time"], e["event_id"]))
        row = {"truth_id": gt["id"], "type": gt["type"], "occurred": gt["time"], "occurred_utc": iso(gt["time"]),
               "lat": gt["lat"], "lon": gt["lon"], "event_id": None, "keys": [], "surge_time": None,
               "detection_delay_hours": None, "korean_first_covered": None, "korean_delay_hours": None,
               "korean_class": None, "other_event_ids": []}
        if ok:
            e = ok[0]
            fc = e.get("first_covered_time")
            row.update(event_id=e["event_id"], keys=list(e["keys"]), surge_time=e["surge_time"],
                       surge_time_utc=iso(e["surge_time"]),
                       detection_delay_hours=(e["surge_time"] - gt["time"]) / H,
                       korean_first_covered=fc, korean_delay_hours=None if fc is None else (fc - gt["time"]) / H,
                       korean_class=e.get("class") if fc is not None else "none_within_7d",
                       other_event_ids=[x["event_id"] for x in ok[1:]])
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- reading slim files
def index_slim_articles(root: str, start: str, end: str, keys) -> dict:
    """{key: [(ts, url, themes, places, domain, title), ...]} for the given keys, read from slim files
    (themes and places are not carried by GkgArticle). Same key rules as iter_articles
    (gkg.make_keys, default GkgConfig); URLs are not de-duplicated here (event_articles does)."""
    import gzip
    import json
    import os
    from trendpulse.gkg import GkgConfig, list_days, make_keys, ts_to_epoch, FILE_RE
    want, cfg = set(keys), GkgConfig()
    out = {k: [] for k in want}
    for day in list_days(root, start, end):
        d = os.path.join(root, "slim", day)
        for name in sorted(n for n in os.listdir(d) if FILE_RE.match(n)):
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    ks = [k for k in make_keys(rec, cfg)[0] if k in want]
                    if ks:
                        a = (ts_to_epoch(rec["ts"]), (rec.get("url") or "").strip(), rec.get("themes") or [],
                             rec.get("places") or [], rec.get("domain") or "", rec.get("title") or "")
                        for k in ks:
                            out[k].append(a)
    return out
