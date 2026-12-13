from dataclasses import replace
from datetime import UTC, datetime, timedelta

from core.domain import Match
from core.schedule import Filters, QuerySession, View, calendar_matches
from core.sync import ScheduleData

NOW = datetime(2026, 12, 12, 16, tzinfo=UTC)  # Beijing midnight
MATCH = Match("1", "英雄联盟", "LPL", "BLG", "TES", NOW, "not_started")
FILTERS = Filters(frozenset({"英雄联盟"}), frozenset({"finished", "running", "not_started"}))


def test_calendar_boundaries_use_beijing_date():
    yesterday = replace(MATCH, id="2", begin_at=NOW - timedelta(seconds=1), status="running")
    last = replace(MATCH, id="3", begin_at=NOW + timedelta(days=7, seconds=-1))
    outside = replace(MATCH, id="4", begin_at=NOW + timedelta(days=7))
    matches = [outside, last, yesterday, MATCH]
    assert calendar_matches(matches, View.TODAY, NOW) == [MATCH]
    assert calendar_matches(matches, View.UPCOMING, NOW) == [yesterday, MATCH, last]
    assert calendar_matches(matches, View.ALL, NOW) == [yesterday, MATCH, last, outside]


def test_recent_includes_six_previous_days_and_today_newest_first():
    today = replace(MATCH, status="finished")
    first = replace(today, begin_at=NOW - timedelta(days=6))
    outside = replace(first, begin_at=first.begin_at - timedelta(seconds=1))
    assert calendar_matches([first, MATCH, today, outside], View.RECENT, NOW) == [today, first]


def test_followup_replay_keeps_parent_without_double_counting():
    won = replace(MATCH, status="finished", home_score=2, away_score=1)
    lost = replace(won, id="2", home_score=0, league="LDL")
    other = replace(won, id="3", home_team="JDG")
    data = ScheduleData((won, lost, other), "test", fetched_at=NOW)
    session = QuerySession()
    all_events = replace(FILTERS, mainstream=False)
    assert len(session.run(data, all_events, now=NOW, query="BLG 最近五场")) == 2
    assert session.run(data, all_events, now=NOW, query="只看赢了的") == [won]
    assert session.run(data, replace(FILTERS, games=frozenset()), now=NOW) == []
    assert session.run(data, FILTERS, now=NOW) == [won]
    assert session.queries == 2 and session.zero_results == 0
    session.reset(clear_history=False)
    assert session.history == ["BLG 最近五场", "只看赢了的"]
    assert session.run(data, FILTERS, now=NOW, view=View.ALL) == [won, other]
    session.reset()
    assert session.history == []


def test_next_match_moves_forward_between_refreshes():
    later = replace(MATCH, id="2", begin_at=NOW + timedelta(hours=1))
    data = ScheduleData((MATCH, later), "test", fetched_at=NOW)
    session = QuerySession()
    assert session.run(data, FILTERS, now=NOW, query="BLG 下一场") == [MATCH]
    assert session.run(data, FILTERS, now=NOW + timedelta(seconds=1)) == [later]
    assert session.queries == 1


def test_same_query_replays_after_new_data_and_beijing_midnight():
    tomorrow = replace(MATCH, id="2", begin_at=NOW + timedelta(days=1))
    session = QuerySession()
    data = ScheduleData((MATCH,), "test", fetched_at=NOW)
    assert session.run(data, FILTERS, now=NOW, query="今天比赛") == [MATCH]
    updated = replace(data, fetched_at=NOW + timedelta(seconds=1), matches=(tomorrow,))
    assert session.run(updated, FILTERS, now=updated.fetched_at) == []
    assert session.run(updated, FILTERS, now=tomorrow.begin_at) == [tomorrow]
    assert session.queries == 1


def test_clarification_is_not_counted_as_no_results():
    session = QuerySession()
    data = ScheduleData((), "test", fetched_at=NOW)
    session.run(data, FILTERS, now=NOW, query="2月31日比赛")
    assert session.clarifications == 1 and session.zero_results == 0
    session.run(data, FILTERS, now=NOW, query="BLG")
    assert session.zero_results == 1
