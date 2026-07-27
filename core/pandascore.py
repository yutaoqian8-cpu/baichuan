from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import requests


PANDASCORE_API = "https://api.pandascore.co"
OPENDOTA_API = "https://api.opendota.com/api"
DEFAULT_TIMEOUT = 15


class DataSourceError(RuntimeError):
    """Raised when no real data provider is available."""


@dataclass(frozen=True)
class Match:
    id: str
    game: str
    league: str
    home_team: str
    away_team: str
    begin_at: datetime
    status: str
    home_score: int | None = None
    away_score: int | None = None
    url: str | None = None

    @property
    def opponents(self) -> str:
        return f"{self.home_team} vs {self.away_team}"

    @property
    def score(self) -> str | None:
        if self.home_score is None or self.away_score is None:
            return None
        return f"{self.home_score} : {self.away_score}"


@dataclass(frozen=True)
class FetchResult:
    matches: list[Match]
    source: str


class EsportsDataClient:
    """Fetch normalized, source-attributed esports match data."""

    def __init__(
        self,
        pandascore_token: str | None = None,
        session: requests.Session | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self.pandascore_token = pandascore_token
        self.session = session or requests.Session()
        self.timeout = timeout
        self.session.headers.update({"User-Agent": "ArenaSchedule/3.0"})

    def fetch_matches(self) -> FetchResult:
        if self.pandascore_token:
            try:
                matches = self._fetch_pandascore()
                if matches:
                    return FetchResult(matches=matches, source="PandaScore")
            except (requests.RequestException, ValueError, KeyError, TypeError):
                # A configured provider should not make the whole dashboard unusable.
                pass

        try:
            matches = self._fetch_opendota()
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise DataSourceError(
                "PandaScore 未配置，且 OpenDota 请求失败"
            ) from exc
        if not matches:
            raise DataSourceError("数据源返回了空结果")
        return FetchResult(matches=matches, source="OpenDota")

    def _get_json(
        self, url: str, *, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        response = self.session.get(url, params=params, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("Unexpected API response")
        return payload

    def _fetch_pandascore(self) -> list[Match]:
        headers = {"Authorization": f"Bearer {self.pandascore_token}"}
        response = self.session.get(
            f"{PANDASCORE_API}/matches",
            headers=headers,
            params={"sort": "-begin_at", "page[size]": 100},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("Unexpected PandaScore response")
        return [match for raw in payload if (match := _parse_pandascore(raw))]

    def _fetch_opendota(self) -> list[Match]:
        payload = self._get_json(f"{OPENDOTA_API}/proMatches")
        return [match for raw in payload if (match := _parse_opendota(raw))]


def _as_datetime(value: str | int | float | None) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("Missing match time")


def _parse_pandascore(raw: dict[str, Any]) -> Match | None:
    opponents = raw.get("opponents") or []
    if len(opponents) < 2:
        return None
    home = opponents[0].get("opponent") or {}
    away = opponents[1].get("opponent") or {}
    results = raw.get("results") or []
    scores = {str(item.get("team_id")): item.get("score") for item in results}
    videogame = raw.get("videogame") or {}
    league = raw.get("league") or {}
    serie = raw.get("serie") or {}
    tournament = raw.get("tournament") or {}
    league_name = " · ".join(
        value
        for value in (league.get("name"), serie.get("full_name"), tournament.get("name"))
        if value
    )
    status = str(raw.get("status") or "unknown")
    return Match(
        id=str(raw["id"]),
        game=str(videogame.get("name") or "Esports"),
        league=league_name,
        home_team=str(home.get("name") or "TBD"),
        away_team=str(away.get("name") or "TBD"),
        begin_at=_as_datetime(raw.get("begin_at") or raw.get("scheduled_at")),
        status=status,
        home_score=scores.get(str(home.get("id"))),
        away_score=scores.get(str(away.get("id"))),
        url=raw.get("official_stream_url"),
    )


def _parse_opendota(raw: dict[str, Any]) -> Match | None:
    home = raw.get("radiant_name")
    away = raw.get("dire_name")
    if not home or not away or not raw.get("match_id"):
        return None
    match_id = str(raw["match_id"])
    return Match(
        id=match_id,
        game="Dota 2",
        league=str(raw.get("league_name") or f"League {raw.get('leagueid', '未知')}").strip(),
        home_team=str(home),
        away_team=str(away),
        begin_at=_as_datetime(raw.get("start_time")),
        status="finished",
        home_score=_optional_int(raw.get("radiant_score")),
        away_score=_optional_int(raw.get("dire_score")),
        url=f"https://www.opendota.com/matches/{match_id}",
    )


def _optional_int(value: Any) -> int | None:
    return int(value) if value is not None else None
