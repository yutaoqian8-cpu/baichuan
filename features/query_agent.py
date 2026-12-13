from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from core.domain import CHINA_TZ as CHINA_TZ
from core.domain import Match
from core.entities import normalize_entity

GAME_PATTERNS = {
    "CS2": (r"\bcs\s*2\b", r"\bcsgo\b", r"反恐精英"),
    "Valorant": (r"(?<![a-z])valorant(?![a-z])", r"瓦(?:罗兰特|洛兰特)", r"无畏契约"),
    "英雄联盟": (r"\blol\b", r"league\s+of\s+legends", r"英雄联盟"),
}
NOISE_WORDS = (
    "帮我",
    "告诉我",
    "查询",
    "查一下",
    "看看",
    "请问",
    "有哪些",
    "有吗",
    "只看",
    "只要",
    "换成",
    "改成",
    "再看",
    "对阵",
    "比赛",
    "赛事",
    "赛程",
    "赛果",
    "结果",
    "比分",
    "一下",
    "查",
    "的",
    "呢",
    "vs",
)
SEARCH_ALIASES = {
    "lpl": ("lpl", "league of legends pro league"),
    "lck": ("lck", "league of legends champions korea", "champions korea"),
    "lec": ("lec", "league of legends emea championship"),
    "lcs": ("lcs", "league championship series"),
    "lcp": ("lcp", "league of legends championship pacific"),
    "blg": ("blg", "bilibili gaming"),
    "tes": ("tes", "top esports"),
    "jdg": ("jdg", "jd gaming", "beijing jdg esports"),
    "wbg": ("wbg", "weibo gaming"),
    "edg": ("edg", "edward gaming"),
    "lng": ("lng", "suzhou lng esports"),
    "nip": ("nip", "ninjas in pyjamas"),
    "tt": ("tt", "thunder talk gaming"),
    "we": ("team we", "xi'an team we"),
    "gen": ("gen.g", "geng", "gen g"),
    "gen.g": ("gen.g", "geng", "gen g"),
    "hle": ("hle", "hanwha life esports"),
    "dk": ("dk", "dplus kia"),
    "bro": ("brion", "hanjin brion"),
}


@dataclass(frozen=True)
class QueryIntent:
    games: frozenset[str]
    statuses: frozenset[str]
    start: datetime | None
    end: datetime | None
    keyword: str
    description: str
    limit: int | None = None
    outcome: str | None = None
    issues: tuple[str, ...] = ()


_ABSOLUTE_DATE = re.compile(r"(?<!\d)(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?")
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_FUTURE_DAYS = re.compile(r"(?:未来|接下来)\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*天")
_RECENT_DAYS = re.compile(r"(?:最近|近)\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*天")
_NEXT_MATCH = ("下一场", "下场比赛", "下场")
_WEEK_OFFSETS = {"上周": -7, "上星期": -7, "本周": 0, "这周": 0, "下周": 7, "下星期": 7}
_DAY_OFFSETS = {
    "前天": -2,
    "昨天": -1,
    "昨日": -1,
    "昨晚": -1,
    "今天": 0,
    "今日": 0,
    "今晚": 0,
    "明天": 1,
    "明日": 1,
    "明晚": 1,
    "后天": 2,
}


_CHINESE_DIGITS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


def _parse_count(value: str) -> int | None:
    if value.isdigit():
        number = int(value)
    elif value in _CHINESE_DIGITS:
        number = _CHINESE_DIGITS[value]
    elif value.startswith("十") and len(value) == 2:
        number = 10 + _CHINESE_DIGITS.get(value[1], 0)
    elif len(value) == 2 and value[1] == "十":
        number = _CHINESE_DIGITS.get(value[0], 0) * 10
    elif len(value) == 3 and value[1] == "十":
        number = _CHINESE_DIGITS.get(value[0], 0) * 10 + _CHINESE_DIGITS.get(value[2], 0)
    else:
        return None
    return min(number, 50) if number > 0 else None


def understand_query(text: str, now: datetime | None = None) -> QueryIntent:
    now = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
    raw = unicodedata.normalize("NFKC", text).strip()
    lowered = raw.casefold()
    issues: list[str] = []

    games = {
        game
        for game, patterns in GAME_PATTERNS.items()
        if any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in patterns)
    }
    statuses: set[str] = set()
    if any(word in lowered for word in ("直播", "正在", "进行中", "live", "running")):
        statuses.add("running")
    if any(word in lowered for word in ("未开始", "即将", "未来", "upcoming", "接下来")):
        statuses.add("not_started")
    if any(
        word in lowered
        for word in ("已结束", "最近", "过去", "历史", "赛果", "结果", "比分", "past")
    ):
        statuses.add("finished")
    next_match = any(word in lowered for word in _NEXT_MATCH)
    if next_match:
        statuses.add("not_started")

    outcome: str | None = None
    if any(word in lowered for word in ("赢了", "获胜", "胜利", "赢的")):
        outcome = "win"
        statuses.add("finished")
    if any(word in lowered for word in ("输了", "失利", "落败", "输的")):
        outcome = "loss"
        statuses.add("finished")

    limit: int | None = None
    limit_match = re.search(
        r"(?:最近|近|前|接下来)?\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})\s*场",
        lowered,
    )
    if limit_match:
        limit = _parse_count(limit_match.group(1))
    elif next_match:
        limit = 1

    start: datetime | None = None
    end: datetime | None = None
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    absolute_date = _ISO_DATE.search(lowered) or _ABSOLUTE_DATE.search(lowered)
    future_days = _FUTURE_DAYS.search(lowered)
    recent_days = _RECENT_DAYS.search(lowered)
    if absolute_date:
        year, month, day = absolute_date.groups()
        try:
            start = datetime(int(year or now.year), int(month), int(day), tzinfo=CHINA_TZ)
            end = start + timedelta(days=1)
        except (OverflowError, ValueError):
            start = None
            issues.append("日期无效，请检查月份和日期")
    elif future_days:
        start = now
        end = now + timedelta(days=min(_parse_count(future_days.group(1)) or 1, 31))
    elif recent_days:
        start = now - timedelta(days=min(_parse_count(recent_days.group(1)) or 1, 31))
        end = now
        statuses.add("finished")
    else:
        for word, offset in _DAY_OFFSETS.items():
            if word in lowered:
                start = day_start + timedelta(days=offset)
                end = start + timedelta(days=1)
                break
        for word, offset in _WEEK_OFFSETS.items():
            if start is None and word in lowered:
                start = day_start + timedelta(days=offset - day_start.weekday())
                end = start + timedelta(days=7)
                break

    if next_match:
        start = max(start or now, now)
    if "赛程" in lowered and not statuses and start is None:
        statuses.add("not_started")

    if "finished" in statuses and statuses & {"running", "not_started"}:
        issues.append("查询包含互相冲突的赛事状态，请确认需要哪一种状态")

    intent = QueryIntent(
        games=frozenset(games),
        statuses=frozenset(statuses),
        start=start,
        end=end,
        keyword=_extract_keyword(raw),
        description="",
        limit=limit,
        outcome=outcome,
        issues=tuple(issues),
    )
    return replace(intent, description=describe_intent(intent))


def describe_intent(intent: QueryIntent) -> str:
    parts = []
    if intent.games:
        parts.append("、".join(sorted(intent.games)))
    if intent.statuses:
        names = {"running": "进行中", "not_started": "未开始", "finished": "已结束"}
        parts.append("、".join(names[item] for item in sorted(intent.statuses)))
    if intent.start and intent.end:
        last = intent.end - timedelta(microseconds=1)
        date_range = (
            f"{intent.start:%m-%d}"
            if last.date() == intent.start.date()
            else (f"{intent.start:%m-%d} 至 {last:%m-%d}")
        )
        parts.append(date_range)
    if intent.keyword:
        parts.append(intent.keyword)
    if intent.limit:
        parts.append(f"前 {intent.limit} 场")
    if intent.outcome:
        parts.append("胜场" if intent.outcome == "win" else "负场")
    return " · ".join(parts) if parts else "全部赛事"


def _extract_keyword(raw: str) -> str:
    keyword = re.sub("|".join(_NEXT_MATCH), " ", raw)
    keyword = re.sub(
        r"(?:最近|近|前|接下来)?\s*(?:\d{1,2}|[一二两三四五六七八九十]{1,3})\s*场",
        " ",
        keyword,
        flags=re.IGNORECASE,
    )
    for date_pattern in (_ABSOLUTE_DATE, _ISO_DATE, _FUTURE_DAYS, _RECENT_DAYS):
        keyword = date_pattern.sub(" ", keyword)
    for patterns in GAME_PATTERNS.values():
        for pattern in patterns:
            keyword = re.sub(pattern, " ", keyword, flags=re.IGNORECASE)
    removals = (
        *NOISE_WORDS,
        *_DAY_OFFSETS,
        *_WEEK_OFFSETS,
        "接下来",
        "直播",
        "正在",
        "进行中",
        "未开始",
        "即将",
        "未来",
        "最近",
        "过去",
        "历史",
        "已结束",
        "live",
        "running",
        "upcoming",
        "past",
        "赢了",
        "获胜",
        "胜利",
        "赢的",
        "输了",
        "失利",
        "落败",
        "输的",
    )
    for word in sorted(removals, key=len, reverse=True):
        pattern = rf"(?<![a-z]){word}(?![a-z])" if word.isascii() else re.escape(word)
        keyword = re.sub(pattern, " ", keyword, flags=re.IGNORECASE)
    keyword = re.sub(r"[，。！？,!?：:、]+|(?<!\w)\.|\.(?!\w)", " ", keyword)
    return re.sub(r"\s+", " ", keyword).strip()


def query_matches(
    matches: list[Match],
    intent: QueryIntent,
    *,
    aliases: Mapping[str, tuple[str, ...]] | None = None,
    favorite_teams: tuple[str, ...] = (),
) -> list[Match]:
    result: list[Match] = []
    for match in matches:
        local_time = match.begin_at.astimezone(CHINA_TZ)
        if intent.games and match.game not in intent.games:
            continue
        if intent.statuses and match.status not in intent.statuses:
            continue
        if intent.start and local_time < intent.start:
            continue
        if intent.end and local_time >= intent.end:
            continue
        fields = (match.home_team, match.away_team, match.league)
        if intent.keyword and not _matches_keyword(intent.keyword, fields, aliases):
            continue
        if intent.outcome and not _matches_outcome(match, intent, aliases):
            continue
        result.append(match)

    if intent.limit and intent.statuses in ({"not_started"}, {"finished"}):
        ordered = sorted(
            result, key=lambda match: match.begin_at, reverse="finished" in intent.statuses
        )
    else:
        ordered = sorted(
            result,
            key=lambda match: (
                -_relevance_score(match, intent, favorite_teams),
                match.begin_at.timestamp()
                if match.status != "finished"
                else -match.begin_at.timestamp(),
            ),
        )
    return ordered[: intent.limit] if intent.limit else ordered


def _matches_keyword(
    keyword: str,
    fields: tuple[str, ...],
    aliases: Mapping[str, tuple[str, ...]] | None = None,
) -> bool:
    aliases = aliases or {}
    for term in keyword.casefold().split():
        candidates = aliases.get(term, SEARCH_ALIASES.get(term, (term,)))
        if not any(
            _field_matches(candidate, field) for candidate in candidates for field in fields
        ):
            return False
    return True


def _field_matches(candidate: str, field: str) -> bool:
    candidate_key, field_key = normalize_entity(candidate), normalize_entity(field)
    if not candidate_key:
        return False
    if candidate_key == field_key:
        return True
    if candidate_key.isascii() and len(candidate_key) <= 3:
        term = re.escape(candidate.casefold())
        return bool(re.search(rf"(?<![a-z0-9]){term}(?![a-z0-9])", field.casefold()))
    return candidate_key in field_key


def team_score_difference(
    match: Match, keyword: str, aliases: Mapping[str, tuple[str, ...]] | None
) -> int | None:
    if match.status != "finished" or match.home_score is None or match.away_score is None:
        return None
    aliases = aliases or {}
    candidates = {
        candidate
        for term in keyword.casefold().split()
        for candidate in aliases.get(term, SEARCH_ALIASES.get(term, (term,)))
    }
    home = any(_field_matches(candidate, match.home_team) for candidate in candidates)
    away = any(_field_matches(candidate, match.away_team) for candidate in candidates)
    if home == away:
        return None
    difference = match.home_score - match.away_score
    return difference if home else -difference


def _matches_outcome(
    match: Match,
    intent: QueryIntent,
    aliases: Mapping[str, tuple[str, ...]] | None,
) -> bool:
    difference = team_score_difference(match, intent.keyword, aliases)
    return difference is not None and (
        difference > 0 if intent.outcome == "win" else difference < 0
    )


def _relevance_score(match: Match, intent: QueryIntent, favorite_teams: tuple[str, ...]) -> int:
    score = {"running": 100, "not_started": 60, "finished": 30}.get(match.status, 0)
    opponents = normalize_entity(match.opponents)
    if any(normalize_entity(team) in opponents for team in favorite_teams):
        score += 25
    if any(
        term in match.league.casefold()
        for term in ("playoff", "final", "major", "world", "masters", "champions")
    ):
        score += 8
    if intent.keyword and normalize_entity(intent.keyword) in opponents:
        score += 30
    return score
