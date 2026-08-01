from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from core.pandascore import Match

CHINA_TZ = ZoneInfo("Asia/Shanghai")
GAME_PATTERNS = {
    "CS2": (r"\bcs\s*2\b", r"\bcsgo\b", r"反恐精英"),
    "Valorant": (r"\bvalorant\b", r"\b瓦(?:罗兰特|洛兰特)\b", r"\b无畏契约\b"),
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
    "dk": ("dplus kia",),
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
    raw = text.strip()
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
    if any(word in lowered for word in ("未开始", "即将", "未来", "upcoming", "赛程")):
        statuses.add("not_started")
    if any(word in lowered for word in ("已结束", "最近", "过去", "历史", "结果", "比分", "past")):
        statuses.add("finished")
    if any(word in lowered for word in ("下一场", "下场", "接下来")):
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
    elif "下一场" in lowered or "下场比赛" in lowered:
        limit = 1

    start: datetime | None = None
    end: datetime | None = None
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    absolute_date = re.search(
        r"(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?",
        lowered,
    )
    future_days = re.search(r"(?:未来|接下来)\s*(\d{1,2})\s*天", lowered)
    recent_days = re.search(r"(?:最近|近)\s*(\d{1,2})\s*天", lowered)
    if absolute_date:
        year = int(absolute_date.group(1) or now.year)
        try:
            start = datetime(
                year,
                int(absolute_date.group(2)),
                int(absolute_date.group(3)),
                tzinfo=CHINA_TZ,
            )
            end = start + timedelta(days=1)
        except ValueError:
            issues.append("日期无效，请检查月份和日期")
    elif future_days:
        start = now
        end = now + timedelta(days=max(1, min(int(future_days.group(1)), 31)))
    elif recent_days:
        start = now - timedelta(days=max(1, min(int(recent_days.group(1)), 31)))
        end = now
        statuses.add("finished")
    elif "后天" in lowered:
        start = day_start + timedelta(days=2)
        end = start + timedelta(days=1)
    elif any(word in lowered for word in ("明天", "明日", "明晚")):
        start = day_start + timedelta(days=1)
        end = start + timedelta(days=1)
    elif any(word in lowered for word in ("今天", "今日", "今晚")):
        start = day_start
        end = start + timedelta(days=1)
    elif any(word in lowered for word in ("本周", "这周", "未来7天", "未来七天")):
        start = now
        end = now + timedelta(days=7)

    if "running" in statuses and "finished" in statuses:
        issues.append("查询同时要求“进行中”和“已结束”，请确认需要哪一种状态")

    keyword = _extract_keyword(raw)
    parts: list[str] = []
    if games:
        parts.append("游戏：" + "、".join(sorted(games)))
    if statuses:
        status_names = {"running": "进行中", "not_started": "未开始", "finished": "已结束"}
        parts.append("状态：" + "、".join(status_names[item] for item in sorted(statuses)))
    if start and end:
        parts.append(f"时间：{start:%m-%d} 至 {end:%m-%d}")
    if keyword:
        parts.append(f"关键词：{keyword}")
    if limit:
        parts.append(f"数量：前 {limit} 场")
    if outcome:
        parts.append("赛果：胜场" if outcome == "win" else "赛果：负场")

    return QueryIntent(
        games=frozenset(games),
        statuses=frozenset(statuses),
        start=start,
        end=end,
        keyword=keyword,
        description="；".join(parts) if parts else "全部赛事",
        limit=limit,
        outcome=outcome,
        issues=tuple(issues),
    )


def _extract_keyword(raw: str) -> str:
    keyword = re.sub(r"下一场|下场比赛", " ", raw, flags=re.IGNORECASE)
    keyword = re.sub(
        r"(?:最近|近|前|接下来)?\s*(?:\d{1,2}|[一二两三四五六七八九十]{1,3})\s*场",
        " ",
        keyword,
        flags=re.IGNORECASE,
    )
    keyword = re.sub(
        r"(?:(?:\d{4})\s*年\s*)?\d{1,2}\s*月\s*\d{1,2}\s*[日号]?",
        " ",
        keyword,
    )
    keyword = re.sub(r"(?:未来|接下来|最近|近)\s*\d{1,2}\s*天", " ", keyword)
    for patterns in GAME_PATTERNS.values():
        for pattern in patterns:
            keyword = re.sub(pattern, " ", keyword, flags=re.IGNORECASE)
    removals = (
        *NOISE_WORDS,
        "今天",
        "今日",
        "明天",
        "明日",
        "明晚",
        "后天",
        "今晚",
        "本周",
        "这周",
        "未来7天",
        "未来七天",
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
        keyword = re.sub(re.escape(word), " ", keyword, flags=re.IGNORECASE)
    keyword = re.sub(r"[，。！？,.!?：:、]+", " ", keyword)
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
        haystack = f"{match.home_team} {match.away_team} {match.league}".casefold()
        if intent.keyword and not _matches_keyword(intent.keyword, haystack, aliases):
            continue
        if intent.outcome and not _matches_outcome(match, intent, aliases):
            continue
        result.append(match)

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
    haystack: str,
    aliases: Mapping[str, tuple[str, ...]] | None = None,
) -> bool:
    normalized_haystack = _normalize_search_text(haystack)
    aliases = aliases or {}
    for term in (item for item in re.split(r"\s+", keyword.casefold()) if item):
        candidates = aliases.get(term, SEARCH_ALIASES.get(term, (term,)))
        if not any(
            candidate.casefold() in haystack
            or _normalize_search_text(candidate) in normalized_haystack
            for candidate in candidates
        ):
            return False
    return True


def _matches_outcome(
    match: Match,
    intent: QueryIntent,
    aliases: Mapping[str, tuple[str, ...]] | None,
) -> bool:
    if match.status != "finished" or match.home_score is None or match.away_score is None:
        return False
    terms = [term for term in re.split(r"\s+", intent.keyword.casefold()) if term]
    candidates = {
        _normalize_search_text(candidate)
        for term in terms
        for candidate in (aliases or {}).get(term, SEARCH_ALIASES.get(term, (term,)))
    }
    home = _normalize_search_text(match.home_team)
    away = _normalize_search_text(match.away_team)
    if any(candidate in home or home in candidate for candidate in candidates):
        won = match.home_score > match.away_score
    elif any(candidate in away or away in candidate for candidate in candidates):
        won = match.away_score > match.home_score
    else:
        return False
    return won if intent.outcome == "win" else not won


def _relevance_score(match: Match, intent: QueryIntent, favorite_teams: tuple[str, ...]) -> int:
    score = {"running": 100, "not_started": 60, "finished": 30}.get(match.status, 0)
    opponents = _normalize_search_text(match.opponents)
    if any(_normalize_search_text(team) in opponents for team in favorite_teams):
        score += 25
    if any(
        term in match.league.casefold()
        for term in ("playoff", "final", "major", "world", "masters", "champions")
    ):
        score += 8
    if intent.keyword and _normalize_search_text(intent.keyword) in opponents:
        score += 30
    return score


def _normalize_search_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", normalized)
