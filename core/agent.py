"""Deterministic query agent for ArenaSchedule.

The agent intentionally keeps data retrieval and language understanding separate:
PandaScore remains the source of truth, while this module explains the parsed
intent and provides useful recovery suggestions when a query has no matches.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from core.pandascore import Match
from features.query_agent import QueryIntent, query_matches, understand_query


@dataclass(frozen=True)
class AgentResponse:
    """A UI-agnostic answer returned by :class:`ArenaScheduleAgent`."""

    intent: QueryIntent
    matches: tuple[Match, ...]
    message: str
    suggestions: tuple[str, ...] = ()


class ArenaScheduleAgent:
    """Understand a Chinese esports query and explain the result.

    This is deliberately deterministic rather than LLM-backed. It keeps user
    queries and API tokens local, is inexpensive to run, and can be regression
    tested without network access.
    """

    def answer(
        self,
        query: str,
        matches: list[Match],
        *,
        now: datetime | None = None,
    ) -> AgentResponse:
        intent = understand_query(query, now=now)
        selected = tuple(query_matches(matches, intent))

        if not query.strip():
            return AgentResponse(
                intent=intent,
                matches=selected,
                message=f"当前筛选条件下共有 {len(selected)} 场赛事。",
            )

        if selected:
            limit_text = f"，按要求展示前 {intent.limit} 场" if intent.limit else ""
            return AgentResponse(
                intent=intent,
                matches=selected,
                message=(
                    f"我理解的查询：{intent.description}。找到 {len(selected)} 场{limit_text}。"
                ),
            )

        reason, suggestions = self._diagnose_empty(matches, intent)
        return AgentResponse(
            intent=intent,
            matches=(),
            message=f"我理解的查询：{intent.description}。{reason}",
            suggestions=tuple(suggestions),
        )

    @staticmethod
    def _diagnose_empty(
        matches: list[Match], intent: QueryIntent
    ) -> tuple[str, list[str]]:
        """Find the narrowest constraint that caused an empty result."""
        suggestions: list[str] = []

        if intent.keyword:
            without_keyword = replace(intent, keyword="", limit=None)
            nearby = query_matches(matches, without_keyword)
            if nearby:
                suggestions.extend(("检查战队/联赛简称", "去掉关键词后重试"))
                return (
                    f"时间、游戏和状态条件内有 {len(nearby)} 场，但没有赛事匹配关键词"
                    f"“{intent.keyword}”。",
                    suggestions,
                )

        if intent.start or intent.end:
            without_time = replace(intent, start=None, end=None, limit=None)
            nearby = query_matches(matches, without_time)
            if nearby:
                suggestions.extend(("扩大日期范围", "查看本周赛事"))
                return (
                    f"其他条件能匹配 {len(nearby)} 场，但指定时间范围内没有赛事。",
                    suggestions,
                )

        if intent.statuses:
            without_status = replace(intent, statuses=frozenset(), limit=None)
            nearby = query_matches(matches, without_status)
            if nearby:
                suggestions.extend(("查看全部状态", "检查赛事是否延期"))
                return (
                    f"其他条件能匹配 {len(nearby)} 场，但赛事状态不符合要求。",
                    suggestions,
                )

        if intent.games:
            without_game = replace(intent, games=frozenset(), limit=None)
            nearby = query_matches(matches, without_game)
            if nearby:
                suggestions.extend(("查看全部游戏", "检查游戏名称"))
                return (
                    f"其他条件能匹配 {len(nearby)} 场，但所选游戏中没有结果。",
                    suggestions,
                )

        suggestions.extend(("放宽左侧筛选条件", "刷新赛事数据"))
        return "当前数据中没有符合全部条件的赛事。", suggestions
