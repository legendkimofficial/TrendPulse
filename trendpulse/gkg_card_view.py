"""Display-only additions to the live event cards (cards.json is not changed).

GKG extracts people, organisations and places from the article body, so the key that surged is often a side
figure of the story (a police officer quoted in a murder report, a singer at a parade). The entity name alone
does not tell a reader what happened. This module adds three fields when cards are served:

- ``headline``: what the card is about. The model's title when the card has an LLM summary, otherwise the title
  shared by the most outlets among the card's articles (ties: earliest listed). ``None`` when nothing is usable.
- ``caution``: a short Korean warning when the evidence is weak: three or more listed articles, all from one site,
  all with different titles, and no title contains any word of the entity names (e.g. an aggregator whose
  sidebar mentions the name on every page). One site repeating one title (a radio network syndicating a story)
  is not warned about. The card then keeps its entity name as the title (``headline`` is ``None``), since the
  LLM title summarises those same articles.
- ``related``: other cards that are probably the same event, surges at most 72 hours apart and either one card's
  name words all contained in the other's (two or more words, e.g. "abrego garcia" and "kilmar abrego garcia")
  or a listed article URL in common. At most five, nearest surge first. Their Korean coverage classes may
  differ; the screen shows both.

The card counts, Korean classes and filters are not changed: these are post-hoc display aids, not part of the
pre-registered or post-hoc judgment rules in rules/.
"""

from __future__ import annotations

import re
from collections import Counter

RELATED_HOURS = 72
RELATED_MAX = 5
_WORD = re.compile(r"[a-z0-9]+")
# words too common in place and organisation names to tie a title to an entity
_GENERIC = frozenset("the and for of new city county state states united kingdom republic north south east west "
                     "national university police party de la".split())
# trailing " | Site name" / " - Site name" on syndicated titles
_SITE_SUFFIX = re.compile(r"\s+[|\-–—]\s+[^|\-–—]{2,40}$")


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if len(w) >= 3 and w not in _GENERIC}


def _name_words(card: dict) -> set[str]:
    out: set[str] = set()
    for n in card.get("names") or []:
        out |= _words(str(n.get("name", "")).split(",")[0])    # "city, state, country" -> the city only
    return out


def _articles(card: dict) -> list[dict]:
    seen, out = set(), []
    for a in (card.get("evidence") or []) + (card.get("sources") or []):
        key = (a.get("url") or "", a.get("title") or "")
        if key not in seen:
            seen.add(key)
            out.append(a)
    return out


def _norm_title(title: str) -> str:
    return _SITE_SUFFIX.sub("", (title or "").strip()).strip()


def caution(card: dict) -> str | None:
    arts = [a for a in _articles(card) if a.get("title")]
    if len(arts) < 3:
        return None
    domains = {a.get("domain") for a in arts}
    titles = {_norm_title(a["title"]).lower() for a in arts}
    names = _name_words(card)
    if len(domains) == 1 and len(titles) == len(arts) and names and not any(names & _words(a["title"]) for a in arts):
        return f"근거 기사가 한 사이트({next(iter(domains))})에서만 나왔고 제목에 이름이 없습니다. 개체 추출 오류일 수 있습니다."
    return None


def headline(card: dict, warned: bool = False) -> dict | None:
    if warned:
        return None
    llm = card.get("summary_llm")
    if llm and llm.get("title"):
        return {"text": str(llm["title"]), "source": "llm", "label": llm.get("label") or "LLM 요약"}
    arts = [a for a in _articles(card) if a.get("title")]
    if not arts:
        return None
    outlets: dict[str, set] = {}
    first: dict[str, str] = {}
    for a in arts:
        t = _norm_title(a["title"])
        if t:
            outlets.setdefault(t.lower(), set()).add(a.get("domain"))
            first.setdefault(t.lower(), t)
    if not outlets:
        return None
    order = list(first)                                 # insertion order = listed order
    best = max(order, key=lambda k: (len(outlets[k]), -order.index(k)))
    return {"text": first[best], "source": "article", "outlets": len(outlets[best])}


def related(cards: list[dict]) -> dict[str, list[dict]]:
    """card_id -> the other cards that are probably the same event (see the module docstring)."""
    info = []
    for c in cards:
        if c.get("card_id"):
            urls = {a["url"] for a in _articles(c) if a.get("url")}
            info.append((c, _name_words(c), urls, c.get("surge_time")))
    pairs: dict[str, list[tuple[float, dict]]] = {}
    for i, (a, wa, ua, ta) in enumerate(info):
        for b, wb, ub, tb in info[i + 1:]:
            gap = abs(ta - tb) if ta is not None and tb is not None else 0.0
            if gap > RELATED_HOURS * 3600:
                continue
            same_name = min(len(wa), len(wb)) >= 2 and (wa <= wb or wb <= wa)
            if not (same_name or ua & ub):
                continue
            for x, y in ((a, b), (b, a)):
                pairs.setdefault(x["card_id"], []).append((gap, {
                    "card_id": y["card_id"], "name": (y.get("names") or [{}])[0].get("name", ""),
                    "class": y["korean"]["class"], "status_ko": y["korean"].get("status_ko", "")}))
    return {k: [r for _, r in sorted(v, key=lambda t: (t[0], t[1]["card_id"]))[:RELATED_MAX]] for k, v in pairs.items()}


def decorate(cards: list[dict]) -> list[dict]:
    """Copies of the cards with headline, caution and related added (input cards are not modified)."""
    rel = related(cards)
    out = []
    for c in cards:
        warn = caution(c)
        out.append({**c, "caution": warn, "headline": headline(c, warned=bool(warn)),
                    "related": rel.get(c.get("card_id"), [])})
    return out
