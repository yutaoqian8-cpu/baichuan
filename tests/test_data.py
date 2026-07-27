from datetime import datetime, timezone

from core.pandascore import _parse_match
from features.query_agent import query_matches, understand_query


def sample_match(game: str = "英雄联盟"):
    return _parse_match(
        {
            "id": 7,
            "begin_at": "2026-07-28T12:00:00Z",
            "status": "not_started",
            "league": {"name": "LPL"},
            "serie": {"full_name": "2026 Summer"},
            "tournament": {"name": "Regular Season"},
            "opponents": [
                {"opponent": {"id": 1, "name": "BLG"}},
                {"opponent": {"id": 2, "name": "TES"}},
            ],
            "results": [],
            "number_of_games": 3,
        },
        game,
        "not_started",
    )


def test_parse_match():
    match = sample_match()
    assert match is not None
    assert match.opponents == "BLG vs TES"
    assert match.league == "LPL · 2026 Summer · Regular Season"
    assert match.best_of == 3
    assert match.begin_at.tzinfo == timezone.utc


def test_natural_language_query():
    match = sample_match()
    assert match is not None
    now = datetime(2026, 7, 28, 8, 0, tzinfo=timezone.utc)
    intent = understand_query("查一下今天 BLG 的 LOL 比赛", now=now)
    assert intent.games == frozenset({"英雄联盟"})
    assert intent.keyword == "BLG"
    assert query_matches([match], intent) == [match]


def test_query_filters_wrong_game():
    match = sample_match()
    assert match is not None
    intent = understand_query("CS2")
    assert query_matches([match], intent) == []
