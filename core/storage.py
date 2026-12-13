"""Safe local cache for normalized match data (never API credentials)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from core.domain import Match
from core.sync import CacheSnapshot as CacheSnapshot


class MatchCache:
    def __init__(
        self,
        path: Path | str = Path(".cache") / "matches.json",
        *,
        fresh_for: timedelta = timedelta(minutes=15),
    ) -> None:
        self.path = Path(path)
        self.fresh_for = fresh_for

    def save(self, matches: list[Match], fetched_at: datetime | None = None) -> None:
        timestamp = (fetched_at or datetime.now(UTC)).astimezone(UTC)
        payload = {
            "version": 1,
            "fetched_at": timestamp.isoformat(),
            "matches": [_serialize_match(match) for match in matches],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=self.path.parent, suffix=".tmp", mode="w", encoding="utf-8", delete=False
        ) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            except (OSError, TypeError, ValueError):
                handle.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def load(self, now: datetime | None = None) -> CacheSnapshot | None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("version") != 1:
                return None
            fetched_at = datetime.fromisoformat(payload["fetched_at"])
            if fetched_at.tzinfo is None or not isinstance(payload["matches"], list):
                return None
            matches = tuple(_deserialize_match(item) for item in payload["matches"])
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None
        current = (now or datetime.now(UTC)).astimezone(UTC)
        return CacheSnapshot(
            matches=matches,
            fetched_at=fetched_at,
            stale=current - fetched_at.astimezone(UTC) > self.fresh_for,
        )


def _serialize_match(match: Match) -> dict[str, Any]:
    data = asdict(match)
    data["begin_at"] = match.begin_at.isoformat()
    return data


def _deserialize_match(data: dict[str, Any]) -> Match:
    return Match(
        id=str(data["id"]),
        game=str(data["game"]),
        league=str(data["league"]),
        home_team=str(data["home_team"]),
        away_team=str(data["away_team"]),
        begin_at=datetime.fromisoformat(data["begin_at"]),
        status=str(data["status"]),
        home_score=data.get("home_score"),
        away_score=data.get("away_score"),
        best_of=data.get("best_of"),
        stream_url=data.get("stream_url"),
        league_name=data.get("league_name"),
        series=data.get("series"),
        stage=data.get("stage"),
        rescheduled=data.get("rescheduled", False),
    )


class MemoryCache:
    """Keep a visitor's last complete schedule in their own session."""

    def __init__(self) -> None:
        self.snapshot: CacheSnapshot | None = None

    def save(self, matches: list[Match], fetched_at: datetime) -> None:
        self.snapshot = CacheSnapshot(tuple(matches), fetched_at, False)

    def load(self, now: datetime) -> CacheSnapshot | None:
        if self.snapshot is None:
            return None
        return replace(self.snapshot, stale=now - self.snapshot.fetched_at > timedelta(minutes=15))
