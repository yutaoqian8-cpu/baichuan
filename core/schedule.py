"""Calendar and conversation use cases shared by the UI and other clients."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from core.agent import AgentResponse, ArenaScheduleAgent, ConversationContext
from core.competitions import is_mainstream_match
from core.domain import CHINA_TZ, PAST_DAYS, UPCOMING_DAYS, Match
from core.sync import ScheduleData


class View(StrEnum):
    UPCOMING = "未来 7 天与直播"
    TODAY = "今天"
    RECENT = "近 7 天赛果"
    ALL = "全部已加载"


@dataclass(frozen=True)
class Filters:
    games: frozenset[str]
    statuses: frozenset[str]
    mainstream: bool = True
    favorites: tuple[str, ...] = ()

    def select(self, matches: tuple[Match, ...]) -> list[Match]:
        return [
            match
            for match in matches
            if match.game in self.games
            and match.status in self.statuses
            and (not self.mainstream or is_mainstream_match(match))
        ]


def calendar_matches(matches: list[Match], view: View, now: datetime) -> list[Match]:
    today = now.astimezone(CHINA_TZ).date()

    def include(match: Match) -> bool:
        day = match.begin_at.astimezone(CHINA_TZ).date()
        if view == View.TODAY:
            return day == today
        if view == View.RECENT:
            return match.status == "finished" and today - timedelta(days=6) <= day <= today
        if view == View.UPCOMING:
            return match.status == "running" or (
                match.status == "not_started"
                and now <= match.begin_at
                and day < today + timedelta(days=7)
            )
        return True

    return sorted(filter(include, matches), key=lambda m: m.begin_at, reverse=view == View.RECENT)


def outside_window(response: AgentResponse, fetched_at: datetime) -> bool:
    start, end = response.intent.start, response.intent.end
    return bool(
        start
        and end
        and (
            start < fetched_at - timedelta(days=PAST_DAYS)
            or end > fetched_at + timedelta(days=UPCOMING_DAYS)
        )
    )


@dataclass
class QuerySession:
    """Keep the parent context fixed when replaying a follow-up after a filter change."""

    history: list[str] = field(default_factory=list)
    queries: int = 0
    zero_results: int = 0
    clarifications: int = 0
    response: AgentResponse | None = None
    _active: str = ""
    _parent: ConversationContext | None = None
    _signature: tuple[datetime, date, Filters] | None = None

    def reset(self, *, clear_history: bool = True) -> None:
        self.response = None
        self._parent = None
        self._active = ""
        self._signature = None
        if clear_history:
            self.history.clear()

    def run(
        self,
        data: ScheduleData,
        filters: Filters,
        *,
        now: datetime,
        query: str | None = None,
        view: View = View.UPCOMING,
    ) -> list[Match]:
        submitted = (query or "").strip()
        signature = (data.fetched_at, now.astimezone(CHINA_TZ).date(), filters)
        if submitted:
            self._parent = self.response.context if self.response else None
            self._active = submitted
        if not self._active:
            return calendar_matches(filters.select(data.matches), view, now)

        # A "next match" may pass its start time before the next data refresh.
        expired = (
            self.response is not None
            and any(m.status == "not_started" and m.begin_at < now for m in self.response.matches)
            and self.response.intent.start is not None
            and self.response.intent.end is None
        )
        if submitted or self.response is None or self._signature != signature or expired:
            self.response = ArenaScheduleAgent().answer(
                self._active,
                filters.select(data.matches),
                now=now,
                context=self._parent,
                favorite_teams=filters.favorites,
            )
            self._signature = signature
        if submitted:
            if not self.history or self.history[-1] != submitted:
                self.history.append(submitted)
                self.history = self.history[-5:]
            self.queries += 1
            self.zero_results += int(
                not self.response.matches and self.response.clarification is None
            )
            self.clarifications += int(self.response.clarification is not None)
        return list(self.response.matches)
