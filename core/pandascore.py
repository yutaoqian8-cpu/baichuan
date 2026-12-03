from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PANDASCORE_API = "https://api.pandascore.co"
DEFAULT_TIMEOUT = 10
PAGE_SIZE = 100
MAX_PAGES_PER_ENDPOINT = 10
PAST_DAYS = 30
UPCOMING_DAYS = 30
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
        "league of the americas",
        "league of legends championship pacific",
        "lta",
        "lcp",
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
    league_name: str | None = None
    series: str | None = None
    stage: str | None = None
    rescheduled: bool = False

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
            raise DataSourceError("缺少 PandaScore API Token", code="missing_token")
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        self.token = token.strip()
        self.session = session or _build_session()
        self.timeout = timeout
        self.warnings: tuple[str, ...] = ()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "ArenaSchedule/5.1",
            }
        )

    def fetch_matches(self, *, now: datetime | None = None) -> list[Match]:
        matches: dict[tuple[str, str], Match] = {}
        errors: list[str] = []
        error_codes: list[str] = []
        successful_endpoints = 0
        self.warnings = ()
        now = (now or datetime.now(UTC)).astimezone(UTC)
        windows = {
            "past": (now - timedelta(days=PAST_DAYS), now),
            "upcoming": (now - timedelta(days=1), now + timedelta(days=UPCOMING_DAYS)),
        }

        for game_name, game_endpoint in GAME_ENDPOINTS.items():
            for normalized_status, status_endpoint in STATUS_ENDPOINTS.items():
                endpoint_warnings: list[str] = []
                label = f"{game_name}/{status_endpoint}"
                try:
                    payload = self._get_matches(
                        game_endpoint,
                        status_endpoint,
                        date_window=windows.get(status_endpoint),
                        warnings=endpoint_warnings,
                    )
                except (requests.RequestException, ValueError) as exc:
                    code = _request_error_code(exc)
                    if code == "unauthorized":
                        raise DataSourceError(_error_message(code), code=code) from exc
                    error_codes.append(code)
                    errors.append(f"{label}：{_error_message(code)}")
                    continue

                successful_endpoints += 1
                errors.extend(f"{label}：{warning}" for warning in endpoint_warnings)
                for raw in payload:
                    if not isinstance(raw, dict):
                        continue
                    try:
                        match = _parse_match(raw, game_name, normalized_status)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        continue
                    if match is not None:
                        matches[match.game, match.id] = match

        if not successful_endpoints:
            code = error_codes[0]
            raise DataSourceError(_error_message(code), code=code)

        self.warnings = tuple(errors)
        return sorted(matches.values(), key=lambda item: item.begin_at)

    def _get_matches(
        self,
        game_endpoint: str,
        status_endpoint: str,
        *,
        date_window: tuple[datetime, datetime] | None = None,
        warnings: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        sort = "-begin_at,id" if status_endpoint == "past" else "begin_at,id"
        params: dict[str, str | int] = {"sort": sort, "page[size]": PAGE_SIZE}
        if date_window:
            params["range[begin_at]"] = ",".join(
                bound.isoformat(timespec="seconds").replace("+00:00", "Z")
                for bound in date_window
            )
        collected: list[dict[str, Any]] = []
        for page_number in range(1, MAX_PAGES_PER_ENDPOINT + 1):
            try:
                response = self.session.get(
                    f"{PANDASCORE_API}/{game_endpoint}/matches/{status_endpoint}",
                    params={**params, "page[number]": page_number},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise ValueError("PandaScore 返回了非列表数据")
            except (requests.RequestException, ValueError) as exc:
                if not collected or warnings is None or _request_error_code(exc) == "unauthorized":
                    raise
                warnings.append(f"第 {page_number} 页读取失败，{_error_message(_request_error_code(exc))}")
                return collected
            collected.extend(payload)

            if "next" not in response.links:
                total = getattr(response, "headers", {}).get("X-Total", "")
                if not (total.isdecimal() and len(collected) < int(total)):
                    return collected

        if warnings is not None:
            warnings.append(f"达到 {MAX_PAGES_PER_ENDPOINT} 页上限，仍有赛事未加载")
        return collected


def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=0.5,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    return session


def _request_error_code(error: Exception) -> str:
    if isinstance(error, requests.HTTPError) and error.response is not None:
        if error.response.status_code == 401:
            return "unauthorized"
        if error.response.status_code == 403:
            return "forbidden"
        if error.response.status_code == 429:
            return "rate_limited"
    if isinstance(error, (requests.ConnectionError, requests.Timeout)):
        return "network"
    return "unavailable"


def _error_message(code: str) -> str:
    return {
        "unauthorized": "PandaScore Token 无效",
        "forbidden": "PandaScore Token 没有访问此接口的权限",
        "rate_limited": "PandaScore 请求频率已达上限",
        "network": "暂时无法连接 PandaScore",
    }.get(code, "PandaScore 接口暂不可用")


def is_mainstream_match(match: Match) -> bool:
    """Identify main circuits and international events for the default filter."""
    competition = match.league.casefold()
    blocked = MAINSTREAM_BLOCKLIST.get(match.game, ())
    if any(term in competition for term in blocked):
        return False
    allowed = MAINSTREAM_ALLOWLIST.get(match.game, ())
    return any(
        re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", competition)
        for term in allowed
    )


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
    fallback = None
    for stream in raw.get("streams_list") or []:
        if not isinstance(stream, dict):
            continue
        candidate = stream.get("raw_url") or stream.get("embed_url")
        if not _is_safe_web_url(candidate):
            continue
        if stream.get("official"):
            return candidate
        fallback = fallback or candidate
    return fallback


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

    start = raw.get("begin_at") or raw.get("scheduled_at")
    if status == "not_started":
        start = raw.get("scheduled_at") or start

    return Match(
        id=str(match_id),
        game=game_name,
        league=" · ".join(dict.fromkeys(parts)) or "未标注赛事",
        home_team=str(home.get("name") or "待定"),
        away_team=str(away.get("name") or "待定"),
        begin_at=_parse_datetime(start),
        status=status,
        home_score=scores.get(str(home.get("id"))) if status != "not_started" else None,
        away_score=scores.get(str(away.get("id"))) if status != "not_started" else None,
        best_of=_optional_int(raw.get("number_of_games")),
        stream_url=_stream_url(raw),
        league_name=league.get("name"),
        series=serie.get("full_name") or serie.get("name"),
        stage=tournament.get("name"),
        rescheduled=raw.get("rescheduled") is True,
    )
