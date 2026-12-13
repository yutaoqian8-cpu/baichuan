import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from core.domain import Match
from core.pandascore import EsportsDataClient
from core.storage import MatchCache, MemoryCache
from core.sync import DataSourceError, Feed, load_schedule

NOW = datetime(2026, 12, 13, tzinfo=UTC)
EARLIER = NOW - timedelta(minutes=20)
MATCH = Match("1", "英雄联盟", "LPL", "BLG", "TES", NOW, "running")


class FixtureSource:
    def fetch(self, *, now: datetime) -> Feed:
        assert now == NOW
        return Feed((MATCH,), "fixture")


def test_substitute_provider_and_storage():
    store = MemoryCache()
    result = load_schedule(FixtureSource(), store, now=NOW)
    assert result.source == "fixture" and result.matches == (MATCH,)
    assert load_schedule(None, store, now=NOW).matches == (MATCH,)


def test_partial_sync_preserves_full_snapshot_on_disk(tmp_path):
    store = MatchCache(tmp_path / "events.json")
    store.save([MATCH], EARLIER)
    source = Mock()
    source.fetch.return_value = Feed((), "fixture", ("page 2 missing",))
    partial = load_schedule(source, store, now=NOW)
    assert partial.warnings and not partial.matches
    cached = load_schedule(None, store, now=NOW)
    assert cached.stale and cached.matches == (MATCH,) and cached.fetched_at == EARLIER


def test_invalid_records_are_reported_and_never_replace_good_data():
    store = MemoryCache()
    store.save([MATCH], EARLIER)
    source = EsportsDataClient("fixture")
    source._get_matches = Mock(return_value=[{"id": 1, "begin_at": "invalid"}])
    partial = load_schedule(source, store, now=NOW)
    assert partial.warnings and "格式异常" in partial.warnings[0]
    assert store.load(NOW).matches == (MATCH,)


def test_successfully_empty_season_replaces_old_data():
    store = MemoryCache()
    store.save([MATCH], EARLIER)
    source = Mock()
    source.fetch.return_value = Feed((), "fixture")
    load_schedule(source, store, now=NOW)
    assert store.load(NOW).matches == ()


@pytest.mark.parametrize("code", ["network", "rate_limited", "unavailable"])
def test_transient_errors_only_fall_back_with_snapshot(code):
    store = MemoryCache()
    source = Mock()
    source.fetch.side_effect = DataSourceError("offline", code=code)
    with pytest.raises(DataSourceError, match="offline"):
        load_schedule(source, store, now=NOW)
    store.save([MATCH], EARLIER)
    data = load_schedule(source, store, now=NOW)
    assert data.stale and data.matches == (MATCH,) and data.fetched_at == EARLIER
    assert data.warnings == ("offline",)


@pytest.mark.parametrize("code", ["unauthorized", "forbidden", "missing_token"])
def test_credentials_errors_are_not_hidden_by_cache(code):
    store = MemoryCache()
    store.save([MATCH], EARLIER)
    source = Mock()
    source.fetch.side_effect = DataSourceError("denied", code=code)
    with pytest.raises(DataSourceError, match="denied"):
        load_schedule(source, store, now=NOW)


def test_cache_write_error_does_not_hide_fresh_data():
    store = Mock()
    store.save.side_effect = OSError()
    result = load_schedule(FixtureSource(), store, now=NOW)
    assert result.cache_error and result.matches == (MATCH,) and not result.warnings


def test_invalid_local_timestamp_rejected(tmp_path):
    store = MatchCache(tmp_path / "events.json")
    store.save([MATCH], NOW)
    payload = json.loads(store.path.read_text())
    payload["matches"][0]["begin_at"] = "2026-01-01T12:30:00"
    store.path.write_text(json.dumps(payload))
    assert store.load() is None
    with pytest.raises(DataSourceError) as exc:
        load_schedule(None, store, now=NOW)
    assert exc.value.code == "missing_token"
