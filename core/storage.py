"""Safe local cache for normalized match data (never API credentials)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core.pandascore import Match


@dataclass(frozen=True)
class CacheSnapshot:
    matches: tuple[Match, ...]
    fetched_at: datetime
    stale: bool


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
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def load(self, now: datetime | None = None) -> CacheSnapshot | None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if payload.get("version") != 1:
                return None
            fetched_at = datetime.fromisoformat(payload["fetched_at"])
            if fetched_at.tzinfo is None:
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
    )
