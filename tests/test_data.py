from datetime import timezone

from core.pandascore import _parse_opendota, _parse_pandascore
from features.analytics import build_summary


def test_parse_opendota_match():
    match = _parse_opendota(
        {
            "match_id": 123,
            "start_time": 1_700_000_000,
            "radiant_name": "Alpha",
            "dire_name": "Beta",
            "radiant_score": 2,
            "dire_score": 1,
            "league_name": "Test League",
        }
    )
    assert match is not None
    assert match.score == "2 : 1"
    assert match.begin_at.tzinfo == timezone.utc
    assert match.url.endswith("/123")


def test_parse_pandascore_and_summary():
    match = _parse_pandascore(
        {
            "id": 7,
            "begin_at": "2026-07-27T12:00:00Z",
            "status": "running",
            "videogame": {"name": "League of Legends"},
            "league": {"name": "LPL"},
            "serie": {"full_name": "Summer"},
            "tournament": {"name": "Regular Season"},
            "opponents": [
                {"opponent": {"id": 1, "name": "BLG"}},
                {"opponent": {"id": 2, "name": "TES"}},
            ],
            "results": [
                {"team_id": 1, "score": 1},
                {"team_id": 2, "score": 0},
            ],
        }
    )
    assert match is not None
    assert match.opponents == "BLG vs TES"
    assert match.league == "LPL · Summer · Regular Season"
    assert build_summary([match]).active == 1
