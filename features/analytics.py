from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from core.pandascore import Match


@dataclass(frozen=True)
class Summary:
    total: int
    active: int
    leagues: int
    teams: int


def build_summary(matches: list[Match]) -> Summary:
    return Summary(
        total=len(matches),
        active=sum(match.status in {"running", "not_started"} for match in matches),
        leagues=len({match.league for match in matches if match.league}),
        teams=len(
            {
                team
                for match in matches
                for team in (match.home_team, match.away_team)
                if team and team != "TBD"
            }
        ),
    )


def matches_to_frame(matches: list[Match]) -> pd.DataFrame:
    rows = [
        {
            "时间": match.begin_at.astimezone().strftime("%Y-%m-%d %H:%M"),
            "游戏": match.game,
            "赛事": match.league,
            "主队": match.home_team,
            "客队": match.away_team,
            "比分": match.score or "—",
            "状态": match.status,
            "来源链接": match.url or "",
        }
        for match in matches
    ]
    return pd.DataFrame(rows)
