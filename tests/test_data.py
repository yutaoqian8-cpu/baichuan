from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from core.agent import ArenaScheduleAgent
from core.entities import EntityIndex
from core.pandascore import EsportsDataClient, _parse_match, is_mainstream_match
from core.storage import MatchCache
from features.calendar_export import matches_to_ics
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
    assert match.begin_at.tzinfo == UTC


def test_natural_language_query():
    match = sample_match()
    assert match is not None
    now = datetime(2026, 7, 28, 8, 0, tzinfo=UTC)
    intent = understand_query("查一下今天 BLG 的 LOL 比赛", now=now)
    assert intent.games == frozenset({"英雄联盟"})
    assert intent.keyword == "BLG"
    assert query_matches([match], intent) == [match]


def test_query_filters_wrong_game():
    match = sample_match()
    assert match is not None
    intent = understand_query("CS2")
    assert query_matches([match], intent) == []


def test_query_understands_next_match_and_limit():
    match = sample_match()
    assert match is not None
    intent = understand_query("BLG 下一场比赛")
    assert intent.statuses == frozenset({"not_started"})
    assert intent.keyword == "BLG"
    assert intent.limit == 1
    assert query_matches([match], intent) == [match]


def test_query_understands_recent_chinese_count():
    match = sample_match()
    assert match is not None
    finished = match.__class__(**{**match.__dict__, "status": "finished"})
    intent = understand_query("BLG 最近五场比赛")
    assert intent.statuses == frozenset({"finished"})
    assert intent.keyword == "BLG"
    assert intent.limit == 5
    assert query_matches([finished], intent) == [finished]


def test_query_understands_absolute_date():
    now = datetime(2026, 7, 28, 8, 0, tzinfo=UTC)
    intent = understand_query("8月3日 LPL 赛程", now=now)
    assert intent.start is not None
    assert intent.start.isoformat() == "2026-08-03T00:00:00+08:00"
    assert intent.keyword == "LPL"


def test_team_abbreviation_matches_provider_full_name():
    match = sample_match()
    assert match is not None
    full_name_match = match.__class__(
        **{
            **match.__dict__,
            "home_team": "Bilibili Gaming",
        }
    )
    intent = understand_query("BLG")
    assert query_matches([full_name_match], intent) == [full_name_match]


def test_punctuation_insensitive_team_search():
    match = sample_match()
    assert match is not None
    gen_match = match.__class__(**{**match.__dict__, "home_team": "Gen G"})
    assert query_matches([gen_match], understand_query("GEN.G")) == [gen_match]


def test_league_abbreviation_matches_expanded_name():
    match = sample_match()
    assert match is not None
    expanded_league_match = match.__class__(
        **{
            **match.__dict__,
            "league": "League of Legends Champions Korea · 2026",
        }
    )
    intent = understand_query("LCK")
    assert query_matches([expanded_league_match], intent) == [expanded_league_match]


def test_client_follows_pandascore_pagination():
    class FakeResponse:
        def __init__(self, payload, has_next):
            self._payload = payload
            self.links = {"next": {"url": "page-2"}} if has_next else {}

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class FakeSession:
        def __init__(self):
            self.headers = {}
            self.pages = []

        def get(self, _url, *, params, timeout):
            assert timeout > 0
            page = params["page[number]"]
            self.pages.append(page)
            if page == 1:
                return FakeResponse([{"id": value} for value in range(100)], True)
            return FakeResponse([{"id": 100}], False)

    session = FakeSession()
    client = EsportsDataClient("test-token", session=session)
    payload = client._get_matches("lol", "upcoming")
    assert len(payload) == 101
    assert session.pages == [1, 2]


def test_client_rejects_invalid_timeout():
    with pytest.raises(ValueError, match="timeout"):
        EsportsDataClient("test-token", timeout=0)


def test_parse_match_normalizes_status_and_rejects_unsafe_stream():
    match = _parse_match(
        {
            "id": 8,
            "begin_at": "2026-07-28T12:00:00Z",
            "status": "scheduled",
            "league": {"name": "LPL"},
            "opponents": [],
            "official_stream_url": "javascript:alert(1)",
        },
        "英雄联盟",
        "not_started",
    )
    assert match is not None
    assert match.status == "not_started"
    assert match.stream_url is None


def test_agent_explains_keyword_miss():
    match = sample_match()
    assert match is not None
    response = ArenaScheduleAgent().answer("明天 UNKNOWN LOL 比赛", [match])
    assert response.matches == ()
    assert "关键词" in response.message
    assert response.suggestions


def test_dynamic_entity_index_corrects_typo():
    match = sample_match()
    assert match is not None
    full_name = replace(match, home_team="Bilibili Gaming")
    resolution = EntityIndex([full_name]).resolve("Bilibilii")
    assert resolution.aliases["bilibilii"] == ("Bilibili Gaming",)
    assert resolution.corrected_terms == ("Bilibilii → Bilibili Gaming",)


def test_entity_ambiguity_is_narrowed_by_game():
    match = sample_match()
    assert match is not None
    cs2 = replace(match, game="CS2", home_team="Phoenix")
    valorant = replace(match, game="Valorant", home_team="Phoenix")
    resolution = EntityIndex([cs2, valorant]).resolve("Phoenix", games=frozenset({"CS2"}))
    assert not resolution.ambiguous
    assert resolution.aliases["phoenix"] == ("Phoenix",)


def test_agent_keeps_context_across_follow_up():
    match = sample_match()
    assert match is not None
    finished = replace(match, id="8", status="finished", home_score=2, away_score=1)
    agent = ArenaScheduleAgent()
    first = agent.answer("查 BLG 比赛", [match, finished])
    second = agent.answer("只看赢了的", [match, finished], context=first.context)
    assert [item.id for item in second.matches] == ["8"]
    assert second.intent.keyword == "BLG"
    assert second.intent.outcome == "win"


def test_agent_requests_clarification_for_invalid_date():
    response = ArenaScheduleAgent().answer("2月30日 LPL 比赛", [])
    assert response.clarification is not None
    assert response.confidence < 0.5


def test_favorite_team_increases_relevance():
    match = sample_match()
    assert match is not None
    other = replace(match, id="8", home_team="GEN", away_team="T1")
    intent = understand_query("英雄联盟比赛")
    ordered = query_matches([other, match], intent, favorite_teams=("BLG",))
    assert ordered[0].home_team == "BLG"


def test_match_cache_round_trip(tmp_path):
    match = sample_match()
    assert match is not None
    now = datetime(2026, 7, 28, 8, 0, tzinfo=UTC)
    cache = MatchCache(tmp_path / "matches.json", fresh_for=timedelta(minutes=30))
    cache.save([match], now)
    snapshot = cache.load(now + timedelta(minutes=10))
    assert snapshot is not None
    assert snapshot.matches == (match,)
    assert not snapshot.stale


def test_calendar_export_contains_reminder():
    match = sample_match()
    assert match is not None
    calendar = matches_to_ics([match]).decode("utf-8")
    assert "BEGIN:VCALENDAR" in calendar
    assert "TRIGGER:-PT15M" in calendar
    assert "BLG vs TES" in calendar


def test_mainstream_lol_scope_excludes_local_leagues():
    lpl_match = sample_match()
    assert lpl_match is not None
    local_match = lpl_match.__class__(**{**lpl_match.__dict__, "league": "Prime League · Summer"})
    assert is_mainstream_match(lpl_match)
    assert not is_mainstream_match(local_match)


def test_vct_scope_excludes_challengers():
    match = sample_match("Valorant")
    assert match is not None
    vct_match = match.__class__(
        **{**match.__dict__, "league": "Valorant Champions Tour · Pacific Kickoff"}
    )
    challengers_match = match.__class__(
        **{**match.__dict__, "league": "Valorant Challengers · East"}
    )
    assert is_mainstream_match(vct_match)
    assert not is_mainstream_match(challengers_match)


def test_mainstream_cs2_scope():
    match = sample_match("CS2")
    assert match is not None
    major_match = match.__class__(**{**match.__dict__, "league": "PGL Major · Playoffs"})
    local_match = match.__class__(**{**match.__dict__, "league": "Local Weekend Cup"})
    assert is_mainstream_match(major_match)
    assert not is_mainstream_match(local_match)
