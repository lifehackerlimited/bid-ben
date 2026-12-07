"""Same-day alerts: the few new tenders that are a strong fit for a small firm, so subscribers needn't wait for Monday.

Every daily run writes alerts/latest.json: the tenders published in the last few days that score ALERT_SCORE or more.
The outreach autopilot reads that file and emails each one, once, to the subscribers whose trade and area it matches.

Every fact in the file (value, deadline, place, link) is copied from the official notice's own fields. The score is
arithmetic on those fields, set out in score() below: no AI reads or writes any of it.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from . import notices, places, show
from .niches import NICHES
from .settings import SITE
from .trades import TRADES

ROOT = Path(__file__).resolve().parent.parent
ALERT_SCORE = 85        # out of 100. Below this a tender waits for the Monday issue.
NEW_DAYS = 3            # "new" means published this many days ago or less
MIN_DAYS_LEFT = 7       # no alert for a tender closing sooner than this: not enough time to bid properly
MAX_ALERTS = 40         # a cap on the file, in case a rule change lets a flood through


def score(n: dict, a: dict) -> tuple[int, list[str]]:
    """How strong a fit a tender is for a small firm, 0 to 100, and the reasons in plain words.

    0 means "never alert": it isn't in the "best for small firms" group, or a fact an alert must state (the
    deadline, the place) is missing or looks wrong, so it's left for the Monday issue, which can explain."""
    flags = a["flags"]
    if not a["open"] or a["section"] != "best":
        return 0, []
    if not a["deadline"] or a["days_left"] is None or a["days_left"] < MIN_DAYS_LEFT:
        return 0, []
    if "deadline-after-start" in flags or "deadline-far" in flags:      # the official date itself looks wrong
        return 0, []
    if not n["areas"] and not n["regions"]:                             # nowhere to say it is
        return 0, []
    points, why = 50, ["modest size, open to any firm"]
    if a["size"]:
        points += 10
        why.append("the value is stated")
    kind = a["buyer_type"]
    if kind == "parish":
        points += 15
        why.append("a parish or town council, the easiest first public contract")
    elif kind in ("school", "housing"):
        points += 10
        why.append("a school or housing provider" if kind == "school" else "a housing provider")
    elif kind in ("council", "university", "nhs", "emergency"):
        points += 5
        why.append("a local public body")
    if n["sme"]:
        points += 10
        why.append("the buyer marked it suitable for small firms")
    if a["days_left"] >= 14:
        points += 10
        why.append("two weeks or more to bid")
    elif a["days_left"] >= 10:
        points += 5
    if len(n["areas"]) == 1:
        points += 5
        why.append("in one area")
    if "post" in flags:
        points -= 5
    if "competitive flexible" in n["method_text"].lower() or n["method"] == "selective":
        points -= 10                                                    # a staged process is more work
    return max(0, min(100, points)), why


def _key(n: dict) -> str:
    """The same for a tender whichever feed it came from, so nobody is alerted twice about one contract."""
    words = lambda s: re.sub(r"\W+", " ", s.lower()).strip()        # noqa: E731
    return f"{words(n['title'])}|{words(n['buyer'])}"


def pick(data: dict, today: dt.date) -> list[dict]:
    """Today's alerts, strongest first."""
    everything = [(n, notices.assess(n, today)) for n in data["notices"].values()]
    fresh = show.unique([na for na in everything if na[1]["open"]
                         and 0 <= (today - na[1]["published"]).days <= NEW_DAYS])
    out = []
    for n, a in fresh:
        points, why = score(n, a)
        if points < ALERT_SCORE:
            continue
        covers = sorted(set(n["areas"]) | {s for r in n["regions"] for s in places.areas_in_region(r)})
        label, said = show.view(n, a)
        out.append({
            "id": n["id"], "key": _key(n), "score": points, "why": why,
            "title": n["title"], "buyer": n["buyer"], "url": n["url"],
            "trades": n["trades"], "trade_names": [TRADES[t]["name"] for t in n["trades"]],
            "niches": [slug for slug, niche in NICHES.items() if any(t in niche["trades"] for t in n["trades"])],
            "areas": n["areas"], "regions": n["regions"], "covers": covers, "place": show.place_text(n, a),
            "what": show.excerpt(n["desc"], 280),
            "value": show.value_text(n, a), "value_gbp": n["value"],
            "deadline": a["deadline"].isoformat(), "deadline_text": show.when_text(a["deadline"], today),
            "deadline_kind": n.get("deadline_kind") or "bid",
            "published": a["published"].isoformat(), "sme": bool(n["sme"]),
            "note_label": label, "note": said,
        })
    out.sort(key=lambda x: (-x["score"], x["deadline"], x["title"]))
    return out[:MAX_ALERTS]


def build(data: dict, today: dt.date) -> dict:
    found = pick(data, today)
    feed = {"built": today.isoformat(), "threshold": ALERT_SCORE, "new_days": NEW_DAYS, "site": SITE,
            "source": "Contains public sector information licensed under the Open Government Licence v3.0. "
                      "Sources: Contracts Finder and Find a Tender.",
            "area_names": {slug: a["name"] for slug, a in places.AREAS.items()},
            "alerts": found}
    out = ROOT / "alerts" / "latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(feed, indent=1, ensure_ascii=False) + "\n"
    if not out.exists() or out.read_text(encoding="utf-8") != text:
        out.write_text(text, encoding="utf-8")
    return {"count": len(found)}
