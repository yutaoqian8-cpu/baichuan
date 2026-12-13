"""Provider-independent match records and schedule conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

CHINA_TZ = ZoneInfo("Asia/Shanghai")
PAST_DAYS = 30
UPCOMING_DAYS = 30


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

    def __post_init__(self) -> None:
        if self.begin_at.utcoffset() is None:
            raise ValueError("比赛时间缺少时区")

    @property
    def opponents(self) -> str:
        return f"{self.home_team} vs {self.away_team}"

    @property
    def score(self) -> str | None:
        if self.home_score is None or self.away_score is None:
            return None
        return f"{self.home_score} : {self.away_score}"
