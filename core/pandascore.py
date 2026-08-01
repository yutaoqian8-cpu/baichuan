from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PANDASCORE_API = "https://api.pandascore.co"
DEFAULT_TIMEOUT = 20
PAGE_SIZE = 100
MAX_PAGES_PER_ENDPOINT = 3
GAME_ENDPOINTS = {
    "CS2": "csgo",
    "Valorant": "valorant",
    "英雄联盟": "lol",
}
STATUS_ENDPOINTS = {
    "running": "running",
    "not_started": "upcoming",
    "finished": "past",
}
STATUS_ALIASES = {
    "live": "running",
    "upcoming": "not_started",
    "scheduled": "not_started",
    "postponed": "not_started",
    "past": "finished",
    "completed": "finished",
}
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


class DataSourceError(RuntimeError):
    """Raised when PandaScore cannot provide usable real match data."""

    def __init__(self, message: str, *, code: str = "unavailable") -> None:
        super().__init__(message)
        self.code = code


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
    best_of: int | None = None
    stream_url: str | None = None

    @property
    def opponents(self) -> str:
        return f"{self.home_team} vs {self.away_team}"

    @property
    def score(self) -> str | None:
        if self.home_score is None or self.away_score is None:
            return None
        return f"{self.home_score} : {self.away_score}"


class EsportsDataClient:
    """Load and normalize real CS2, Valorant and LoL fixtures."""

    def __init__(
        self,
        token: str,
        session: requests.Session | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        if not isinstance(token, str) or not token.strip():
            raise DataSourceError("缺少 PandaScore API Token")
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        self.token = token.strip()
        self.session = session or _build_session()
        self.timeout = timeout
        self.warnings: tuple[str, ...] = ()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "ArenaSchedule/4.0",
            }
        )

    def fetch_matches(self) -> list[Match]:
        matches: dict[str, Match] = {}
        errors: list[str] = []

        for game_name, game_endpoint in GAME_ENDPOINTS.items():
            for normalized_status, status_endpoint in STATUS_ENDPOINTS.items():
                try:
                    payload = self._get_matches(game_endpoint, status_endpoint)
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"{game_name}/{status_endpoint}: {exc}")
                    continue

                for raw in payload:
                    try:
                        match = _parse_match(raw, game_name, normalized_status)
                    except (KeyError, TypeError, ValueError):
                        continue
                    if match is not None and is_mainstream_match(match):
                        matches[match.id] = match

        if not matches:
            detail = "；".join(errors[:3])
            suffix = f"（{detail}）" if detail else ""
            code = _classify_error_code(errors)
            message = {
                "unauthorized": "PandaScore Token 无效或没有访问权限",
                "rate_limited": "PandaScore 请求次数已达上限，请稍后重试",
                "network": "暂时无法连接 PandaScore，请检查网络",
            }.get(code, "没有取得可用赛事，请稍后重试")
            raise DataSourceError(f"{message}{suffix}", code=code)

        self.warnings = tuple(errors)

        return sorted(matches.values(), key=lambda item: item.begin_at)

    def _get_matches(self, game_endpoint: str, status_endpoint: str) -> list[dict[str, Any]]:
        sort = "-begin_at" if status_endpoint == "past" else "begin_at"
        collected: list[dict[str, Any]] = []
        for page_number in range(1, MAX_PAGES_PER_ENDPOINT + 1):
            params: dict[str, str | int] = {
                "sort": sort,
                "page[size]": PAGE_SIZE,
                "page[number]": page_number,
            }
            try:
                response = self.session.get(
                    f"{PANDASCORE_API}/{game_endpoint}/matches/{status_endpoint}",
                    params=params,
                    timeout=self.timeout,
                )
                response.raise_for_status()
            except requests.RequestException:
                if not collected:
                    raise
                break

            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("PandaScore 返回了非列表数据")
            collected.extend(payload)

            # PandaScore exposes a rel="next" link when more pages exist.
            # The length check also supports test doubles and proxy responses.
            if len(payload) < PAGE_SIZE or "next" not in response.links:
                break

        return collected


def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    return session


def _classify_error_code(errors: list[str]) -> str:
    combined = " ".join(errors).casefold()
    if "401" in combined or "403" in combined:
        return "unauthorized"
    if "429" in combined or "rate limit" in combined:
        return "rate_limited"
    if any(term in combined for term in ("connection", "timeout", "dns", "proxy")):
        return "network"
    return "unavailable"


def is_mainstream_match(match: Match) -> bool:
    """Keep only top-tier circuits and international events."""
    competition = match.league.casefold()
    blocked = MAINSTREAM_BLOCKLIST.get(match.game, ())
    if any(term in competition for term in blocked):
        return False
    allowed = MAINSTREAM_ALLOWLIST.get(match.game, ())
    return any(term in competition for term in allowed)


def _parse_datetime(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("比赛时间缺失")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("比赛时间缺少时区")
    return parsed


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def _stream_url(raw: dict[str, Any]) -> str | None:
    direct = raw.get("official_stream_url")
    if _is_safe_web_url(direct):
        return direct
    for stream in raw.get("streams_list") or []:
        if not isinstance(stream, dict):
            continue
        candidate = stream.get("raw_url") or stream.get("embed_url")
        if _is_safe_web_url(candidate):
            return candidate
    return None


def _is_safe_web_url(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _parse_match(raw: dict[str, Any], game_name: str, fallback_status: str) -> Match | None:
    match_id = raw.get("id")
    if match_id is None:
        return None

    opponents = raw.get("opponents") or []
    teams: list[dict[str, Any]] = []
    for item in opponents[:2]:
        if isinstance(item, dict):
            team = item.get("opponent") or {}
            teams.append(team if isinstance(team, dict) else {})
    while len(teams) < 2:
        teams.append({})

    home, away = teams
    results = raw.get("results") or []
    scores = {
        str(item.get("team_id")): _optional_int(item.get("score"))
        for item in results
        if isinstance(item, dict) and item.get("team_id") is not None
    }

    league = raw.get("league") or {}
    serie = raw.get("serie") or {}
    tournament = raw.get("tournament") or {}
    parts = [
        str(value).strip()
        for value in (
            league.get("name"),
            serie.get("full_name") or serie.get("name"),
            tournament.get("name"),
        )
        if value
    ]

    status = str(raw.get("status") or fallback_status).casefold()
    if status in {"canceled", "cancelled"}:
        return None
    status = STATUS_ALIASES.get(status, status)
    if status not in STATUS_ENDPOINTS:
        status = fallback_status

    return Match(
        id=str(match_id),
        game=game_name,
        league=" · ".join(dict.fromkeys(parts)) or "未标注赛事",
        home_team=str(home.get("name") or "待定"),
        away_team=str(away.get("name") or "待定"),
        begin_at=_parse_datetime(raw.get("begin_at") or raw.get("scheduled_at")),
        status=status,
        home_score=scores.get(str(home.get("id"))),
        away_score=scores.get(str(away.get("id"))),
        best_of=_optional_int(raw.get("number_of_games")),
        stream_url=_stream_url(raw),
    )
