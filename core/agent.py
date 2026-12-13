"""Conversation-aware, deterministic query agent for ArenaSchedule."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from core.domain import CHINA_TZ, Match
from core.entities import EntityIndex
from features.query_agent import (
    SEARCH_ALIASES,
    QueryIntent,
    describe_intent,
    query_matches,
    team_score_difference,
    understand_query,
)


class IntentFallback(Protocol):
    """Optional extension point for an LLM-backed intent parser."""

    def parse(self, query: str, *, now: datetime | None = None) -> QueryIntent | None: ...


@dataclass(frozen=True)
class ConversationContext:
    games: frozenset[str] = frozenset()
    statuses: frozenset[str] = frozenset()
    start: datetime | None = None
    end: datetime | None = None
    keyword: str = ""
    limit: int | None = None
    outcome: str | None = None

    @classmethod
    def from_intent(cls, intent: QueryIntent) -> ConversationContext:
        return cls(
            games=intent.games,
            statuses=intent.statuses,
            start=intent.start,
            end=intent.end,
            keyword=intent.keyword,
            limit=intent.limit,
            outcome=intent.outcome,
        )


@dataclass(frozen=True)
class Clarification:
    prompt: str
    options: tuple[str, ...]
    queries: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentResponse:
    intent: QueryIntent
    matches: tuple[Match, ...]
    message: str
    suggestions: tuple[str, ...] = ()
    insights: tuple[str, ...] = ()
    clarification: Clarification | None = None
    context: ConversationContext = ConversationContext()
    confidence: float = 1.0


class ArenaScheduleAgent:
    """Understand queries, retain context, resolve entities and explain results."""

    def __init__(self, fallback: IntentFallback | None = None) -> None:
        self.fallback = fallback

    def answer(
        self,
        query: str,
        matches: list[Match],
        *,
        now: datetime | None = None,
        context: ConversationContext | None = None,
        favorite_teams: tuple[str, ...] = (),
    ) -> AgentResponse:
        if _requests_reset(query):
            context = None
            query = ""

        intent = understand_query(query, now=now)
        if query.strip() and intent.description == "全部赛事" and self.fallback:
            intent = self.fallback.parse(query, now=now) or intent
        if context and _is_follow_up(query):
            intent = _merge_context(intent, context)

        current_context = ConversationContext.from_intent(intent)
        if intent.issues:
            options: tuple[str, ...] = (
                ("只看进行中", "只看已结束", "清空条件")
                if "状态" in intent.issues[0]
                else ("查看今天赛事", "查看本周赛事", "清空条件")
            )
            return AgentResponse(
                intent=intent,
                matches=(),
                message=intent.issues[0],
                clarification=Clarification(intent.issues[0], options),
                context=current_context,
                confidence=0.45,
            )

        entity_index = EntityIndex(matches)
        resolution = entity_index.resolve(intent.keyword, SEARCH_ALIASES, intent.games)
        if resolution.ambiguous:
            options = tuple(
                f"{candidate.name}（{candidate.game} · {candidate.kind}）"
                for candidate in resolution.ambiguous
            )
            return AgentResponse(
                intent=intent,
                matches=(),
                message="我找到了多个可能的战队或联赛，需要你确认一下。",
                clarification=Clarification(
                    "你想查询哪一个？",
                    options,
                    tuple(
                        f"换成 {candidate.game} {candidate.name}"
                        for candidate in resolution.ambiguous
                    ),
                ),
                context=current_context,
                confidence=0.55,
            )

        selected = tuple(
            query_matches(
                matches,
                intent,
                aliases=resolution.aliases,
                favorite_teams=favorite_teams,
            )
        )
        corrections = tuple(f"已自动纠正：{item}" for item in resolution.corrected_terms)

        if not query.strip():
            return AgentResponse(
                intent=intent,
                matches=selected,
                message=f"当前筛选条件下共有 {len(selected)} 场赛事。",
                insights=_build_insights(selected, intent, resolution.aliases),
                context=current_context,
            )
        if selected:
            limit_text = f"，最多展示 {intent.limit} 场" if intent.limit else ""
            return AgentResponse(
                intent=intent,
                matches=selected,
                message=f"已找到 {len(selected)} 场符合条件的赛事{limit_text}。",
                suggestions=corrections,
                insights=_build_insights(selected, intent, resolution.aliases),
                context=current_context,
                confidence=0.9 if resolution.corrected_terms else 1.0,
            )

        reason, suggestions = self._diagnose_empty(
            matches, intent, resolution.aliases, favorite_teams
        )
        return AgentResponse(
            intent=intent,
            matches=(),
            message=reason,
            suggestions=tuple((*corrections, *suggestions)),
            context=current_context,
            confidence=0.75,
        )

    @staticmethod
    def _diagnose_empty(
        matches: list[Match],
        intent: QueryIntent,
        aliases: Mapping[str, tuple[str, ...]],
        favorite_teams: tuple[str, ...],
    ) -> tuple[str, tuple[str, ...]]:
        def has_matches(relaxed: QueryIntent) -> bool:
            return bool(
                query_matches(
                    matches,
                    relaxed,
                    aliases=aliases,
                    favorite_teams=favorite_teams,
                )
            )

        if intent.keyword and has_matches(replace(intent, keyword="", limit=None)):
            return "关键词没有匹配到战队或联赛。", ("去掉关键词后重试", "检查战队简称")
        if (intent.start or intent.end) and has_matches(
            replace(intent, start=None, end=None, limit=None)
        ):
            return "指定日期内没有符合条件的赛事。", ("扩大日期范围", "查看本周赛事")
        if intent.statuses and has_matches(replace(intent, statuses=frozenset(), limit=None)):
            return "当前赛事状态不符合要求。", ("查看全部状态", "检查赛事是否延期")
        if intent.games and has_matches(replace(intent, games=frozenset(), limit=None)):
            return "所选游戏中没有符合条件的赛事。", ("查看全部游戏", "检查游戏名称")
        if intent.keyword:
            return (
                f"关键词“{intent.keyword}”在当前日期、游戏和状态条件下没有匹配结果。",
                ("检查战队或联赛名称", "放宽日期与状态条件"),
            )
        return "当前数据中没有符合全部条件的赛事。", ("放宽左侧筛选条件", "刷新赛事数据")


def _merge_context(intent: QueryIntent, context: ConversationContext) -> QueryIntent:
    replacing_dates = intent.start is not None or intent.end is not None
    replacing_status = bool(intent.statuses and intent.statuses != context.statuses)
    merged = replace(
        intent,
        games=intent.games or context.games,
        statuses=intent.statuses or context.statuses,
        start=intent.start if replacing_dates else context.start,
        end=intent.end if replacing_dates else context.end,
        keyword=intent.keyword or context.keyword,
        limit=intent.limit if replacing_status else intent.limit or context.limit,
        outcome=intent.outcome if replacing_status else intent.outcome or context.outcome,
    )
    return replace(merged, description=describe_intent(merged))


def _build_insights(
    matches: tuple[Match, ...],
    intent: QueryIntent,
    aliases: Mapping[str, tuple[str, ...]],
) -> tuple[str, ...]:
    if not matches:
        return ()
    insights: list[str] = []
    running = sum(match.status == "running" for match in matches)
    upcoming = [match for match in matches if match.status == "not_started"]
    if running:
        insights.append(f"当前有 {running} 场正在进行")
    if upcoming:
        next_match = min(upcoming, key=lambda item: item.begin_at)
        insights.append(
            f"下一场：{next_match.opponents} · {next_match.begin_at.astimezone(CHINA_TZ):%m-%d %H:%M}"
        )
    finished = [match for match in matches if match.status == "finished" and match.score]
    if intent.keyword and finished:
        wins, losses = _team_form(finished, intent.keyword, aliases)
        if wins + losses:
            insights.append(f"当前结果中的近期表现：{wins} 胜 {losses} 负")
    return tuple(insights[:3])


def _team_form(
    matches: list[Match],
    keyword: str,
    aliases: Mapping[str, tuple[str, ...]],
) -> tuple[int, int]:
    differences = (team_score_difference(match, keyword, aliases) for match in matches)
    wins = losses = 0
    for difference in differences:
        if difference is not None:
            wins += int(difference > 0)
            losses += int(difference < 0)
    return wins, losses


def _is_follow_up(query: str) -> bool:
    lowered = query.casefold()
    return any(
        marker in lowered
        for marker in ("只看", "只要", "换成", "改成", "再看", "同样", "呢", "赢了", "输了")
    )


def _requests_reset(query: str) -> bool:
    return any(word in query for word in ("清空条件", "重新开始", "全部赛事"))
