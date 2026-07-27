from __future__ import annotations

import re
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
    "查询",
    "查一下",
    "查",
    "看看",
    "比赛",
    "赛事",
    "赛程",
    "结果",
    "比分",
    "的",
    "有哪些",
    "有吗",
    "一下",
)
SEARCH_ALIASES = {
    # Major LoL leagues. Providers sometimes return the acronym and sometimes
    # the expanded English name.
    "lpl": ("lpl", "league of legends pro league"),
    "lck": ("lck", "league of legends champions korea", "champions korea"),
    "lec": ("lec", "league of legends emea championship"),
    "lcs": ("lcs", "league championship series"),
    # Common team abbreviations whose letters are not contained in the full name.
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


def understand_query(text: str, now: datetime | None = None) -> QueryIntent:
    now = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
    raw = text.strip()
    lowered = raw.casefold()

    games = {
        game
        for game, patterns in GAME_PATTERNS.items()
        if any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in patterns)
    }

    statuses: set[str] = set()
    if any(word in lowered for word in ("直播", "正在", "进行中", "live", "running")):
        statuses.add("running")
    if any(word in lowered for word in ("未开始", "即将", "未来", " upcoming", "赛程")):
        statuses.add("not_started")
    if any(word in lowered for word in ("已结束", "最近", "过去", "历史", "结果", "比分", "past")):
        statuses.add("finished")

    start: datetime | None = None
    end: datetime | None = None
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if "后天" in lowered:
        start = day_start + timedelta(days=2)
        end = start + timedelta(days=1)
    elif "明天" in lowered:
        start = day_start + timedelta(days=1)
        end = start + timedelta(days=1)
    elif "今天" in lowered or "今日" in lowered:
        start = day_start
        end = start + timedelta(days=1)
    elif any(word in lowered for word in ("本周", "这周", "未来7天", "未来七天")):
        start = now
        end = now + timedelta(days=7)

    keyword = raw
    for patterns in GAME_PATTERNS.values():
        for pattern in patterns:
            keyword = re.sub(pattern, " ", keyword, flags=re.IGNORECASE)
    for word in (
        *NOISE_WORDS,
        "今天",
        "今日",
        "明天",
        "后天",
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
    ):
        keyword = re.sub(re.escape(word), " ", keyword, flags=re.IGNORECASE)
    keyword = re.sub(r"[，。！？,.!?：:、]+", " ", keyword)
    keyword = re.sub(r"\s+", " ", keyword).strip()

    parts = []
    if games:
        parts.append("游戏：" + "、".join(sorted(games)))
    if statuses:
        status_names = {
            "running": "进行中",
            "not_started": "未开始",
            "finished": "已结束",
        }
        parts.append("状态：" + "、".join(status_names[item] for item in sorted(statuses)))
    if start and end:
        parts.append(f"时间：{start:%m-%d} 至 {end:%m-%d}")
    if keyword:
        parts.append(f"关键词：{keyword}")

    return QueryIntent(
        games=frozenset(games),
        statuses=frozenset(statuses),
        start=start,
        end=end,
        keyword=keyword,
        description="；".join(parts) if parts else "全部赛事",
    )


def query_matches(matches: list[Match], intent: QueryIntent) -> list[Match]:
    result = []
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
        if intent.keyword and not _matches_keyword(intent.keyword, haystack):
            continue
        result.append(match)

    status_order = {"running": 0, "not_started": 1, "finished": 2}
    return sorted(
        result,
        key=lambda match: (
            status_order.get(match.status, 9),
            match.begin_at.timestamp()
            if match.status != "finished"
            else -match.begin_at.timestamp(),
        ),
    )


def _matches_keyword(keyword: str, haystack: str) -> bool:
    """Match every query term, expanding common team and league aliases."""
    terms = [term for term in re.split(r"\s+", keyword.casefold()) if term]
    for term in terms:
        candidates = SEARCH_ALIASES.get(term, (term,))
        if not any(candidate in haystack for candidate in candidates):
            return False
    return True
