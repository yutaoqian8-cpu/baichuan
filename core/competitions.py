"""Editorial rules for the default competition scope."""

import re

from core.domain import Match

MAINSTREAM_ALLOWLIST = {
    "英雄联盟": (
        "lpl",
        "league of legends pro league",
        "lck",
        "champions korea",
        "lec",
        "emea championship",
        "lcs",
        "league championship series",
        "league of the americas",
        "league of legends championship pacific",
        "lta",
        "lcp",
        "mid-season invitational",
        "msi",
        "world championship",
        "worlds",
        "first stand",
    ),
    "Valorant": (
        "valorant champions tour",
        "vct",
        "valorant masters",
        "valorant champions",
    ),
    "CS2": (
        "major",
        "intel extreme masters",
        "iem",
        "esl pro league",
        "esl",
        "blast",
        "pgl",
        "starladder",
        "star ladder",
        "esports world cup",
        "ewc",
    ),
}
MAINSTREAM_BLOCKLIST = {
    "英雄联盟": (
        "challenger",
        "academy",
        "development",
        "ldl",
        "emea masters",
    ),
    "Valorant": (
        "challengers",
        "game changers",
        "ascension",
        "collegiate",
        "academy",
    ),
    "CS2": (
        "academy",
        "regional",
        "open qualifier",
    ),
}


def is_mainstream_match(match: Match) -> bool:
    """Identify main circuits and international events for the default filter."""
    competition = match.league.casefold()
    blocked = MAINSTREAM_BLOCKLIST.get(match.game, ())
    if any(term in competition for term in blocked):
        return False
    allowed = MAINSTREAM_ALLOWLIST.get(match.game, ())
    return any(
        re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", competition)
        for term in allowed
    )
