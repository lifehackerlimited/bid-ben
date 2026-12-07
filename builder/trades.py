"""The trades Bid Ben covers, and how a notice is matched to them.

The trades come from the niche files (niches/<name>.yaml, read by niches.py): each has a name, the CPV codes buyers
file that work under (a code matches by its leading digits), and the words that give it away in a title. To add a
trade, add it to a niche file. To add a whole new kind of firm, add a niche file. Then run the builder: the pages
appear by themselves.

CPV is the buyers' own classification. It's loose: a big repairs framework can list fifty codes, cleaning among
them. So a notice counts for a trade only if its title says so, or it carries one of the trade's codes and at
most MAX_CODES codes in all.
"""
from __future__ import annotations

import re

from .niches import NICHES

MAX_CODES = 3

# trade slug -> its rules, every niche's trades together, in the order the niche files give them
TRADES = {slug: t for niche in NICHES.values() for slug, t in niche["trades"].items()}
ORDER = list(TRADES)


def match_trades(title: str, cpv_codes: list[str], category: str = "") -> list[str]:
    """The trades a notice belongs to, most relevant first. An empty list means it isn't for us."""
    if category == "goods":             # buying mowers or cleaning chemicals, not hiring a contractor
        return []
    title_l = (title or "").lower()
    codes = sorted(set(cpv_codes))
    found = []
    for slug in ORDER:
        t = TRADES[slug]
        text = title_l
        if t["leave_to_others"] and re.search(t["leave_to_others"], text):
            text = re.sub(t["leave_to_others"], " ", text)      # that part belongs on another trade's page
            if not (t["title"] and re.search(t["title"], text)):
                continue
        if t["not_title"] and re.search(t["not_title"], text):
            continue
        in_title = bool(t["title"] and re.search(t["title"], text))
        own = [c for c in codes if t["cpv"] and c.startswith(t["cpv"]) and not (t["not_cpv"] and c.startswith(t["not_cpv"]))]
        if in_title or (own and len(codes) <= MAX_CODES):
            found.append((0 if in_title else 1, ORDER.index(slug), slug))
    return [slug for _, _, slug in sorted(found)]
