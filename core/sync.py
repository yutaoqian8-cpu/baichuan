"""Schedule ingestion. The provider and storage are supplied by the caller."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from core.domain import Match


class DataSourceError(RuntimeError):
    """Raised when a provider cannot provide usable real match data."""

    def __init__(self, message: str, *, code: str = "unavailable") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CacheSnapshot:
    matches: tuple[Match, ...]
    fetched_at: datetime
    stale: bool


@dataclass(frozen=True)
class Feed:
    matches: tuple[Match, ...]
    source: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScheduleData(Feed):
    fetched_at: datetime = field(kw_only=True)
    stale: bool = False
    cache_error: bool = False


class MatchSource(Protocol):
    def fetch(self, *, now: datetime) -> Feed: ...


class SnapshotStore(Protocol):
    def load(self, now: datetime) -> CacheSnapshot | None: ...

    def save(self, matches: list[Match], fetched_at: datetime) -> None: ...


def load_schedule(
    source: MatchSource | None, store: SnapshotStore, *, now: datetime
) -> ScheduleData:
    """Only publish complete snapshots. Never combine old and current scores."""
    now = now.astimezone(UTC)
    if source is None:
        cached = store.load(now)
        if cached is None:
            raise DataSourceError("首次获取真实赛事需要配置数据源 Token", code="missing_token")
        return ScheduleData(
            cached.matches, "本地缓存", fetched_at=cached.fetched_at, stale=cached.stale
        )

    try:
        feed = source.fetch(now=now)
    except DataSourceError as error:
        if error.code in {"unauthorized", "forbidden", "missing_token"}:
            raise
        cached = store.load(now)
        if cached is None:
            raise
        return ScheduleData(
            cached.matches, "降级缓存", (str(error),), fetched_at=cached.fetched_at, stale=True
        )

    cache_error = False
    if not feed.warnings:
        try:
            store.save(list(feed.matches), now)
        except OSError:
            cache_error = True
    return ScheduleData(
        feed.matches, feed.source, feed.warnings, fetched_at=now, cache_error=cache_error
    )
